"""Profile, Line, and Site.

Ownership runs one way: a Line owns its Profiles, and a Profile holds no
back-reference. That keeps Profile a pure, picklable, trivially testable data
object with no cycles.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from nsgeo.elevation import Ground
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement, Placement
from nsgeo.geometry.ruled import RuledLine, grid_run, monotonic_along
from nsgeo.geometry.spacing import MeasuringAxis, gap_steps, walk_sign, wheel_with_carries
from nsgeo.geometry.track import ANCHOR_ALL, Carry, TrackPlacement
from nsgeo.io.dzt import DztHeader
from nsgeo.io.formats import read_header, read_samples, trace_count
from nsgeo.io.header import RadarHeader
from nsgeo.mag import MagFile, MagSetup
from nsgeo.model.cut import Cut
from nsgeo.model.trim import Trim, kept_index
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_fit import StoredFit
from nsgeo.velocity_source import METHOD_FIT, VelocitySource

#: How many lines' sample arrays stay resident. A 30x30 m grid at 0.5 m
#: spacing is about 100 MB in total, so a bound of 16 lines is generous
#: while still preventing unbounded growth over a long session.
_CACHE_SIZE = 16


@dataclass(frozen=True, eq=False)
class Profile:
    """One channel of one radargram. `data` is raw and never mutated.

    Equality is identity (`eq=False`): comparing sample arrays is a test
    concern, done with `np.testing`."""

    data: np.ndarray
    header: RadarHeader

    @property
    def n_samples(self) -> int:
        return int(self.data.shape[0])

    @property
    def n_traces(self) -> int:
        return int(self.data.shape[1])


@lru_cache(maxsize=_CACHE_SIZE)
def _load_profiles(path_str: str, size: int, mtime_ns: int) -> tuple[Profile, ...]:
    """Cached sample load. `size` and `mtime_ns` are part of the key so an
    edited file is not served from a stale entry."""
    path = Path(path_str)
    header = read_header(path)
    stack = read_samples(path, header)
    profiles: list[Profile] = []
    for channel in stack:
        channel.setflags(write=False)
        profiles.append(Profile(data=channel, header=header))
    return tuple(profiles)


def clear_profile_cache() -> None:
    _load_profiles.cache_clear()


@dataclass(frozen=True, eq=False)
class Line:
    """One collected survey line. Headers are eager, samples are lazy.

    Equality and hash are identity (`eq=False`, #89): a line is this object,
    and an edited line is a new object that is not equal to the old one.
    Generated field equality would raise on a field that cannot be compared
    (an array in a placement) and generated hashing already raises on the
    `velocity_fits` dict. Across saves a line is named by its file, through
    `nsgeo.project.line_key`. Comparing two lines' contents is a test
    concern, done field by field."""

    path: Path
    header: RadarHeader
    placement: Placement
    n_traces: int
    velocity: VelocityModel | None = None
    velocity_fits: Mapping[str, StoredFit] = field(default_factory=dict)
    velocity_source: VelocitySource | None = None
    #: The highest fit number this line has ever handed out, so a fit id is
    #: never reused across deletes, saves and loads (spec §8).
    fit_serial: int = 0
    #: Rows of traces taken out of this line, and suggested rows the user kept
    #: (trim spec §5.1). Original 0-based trace numbers, sorted. Trims never
    #: overlap one another; kept rows may overlap anything.
    trims: tuple[Trim, ...] = ()
    kept: tuple[Trim, ...] = ()
    #: Anchor windows of carry rows the user marked Real carry (#263): `(first, last)`
    #: traces, sorted. Changes nothing about placement; `carries()` reads it.
    real_carries: tuple[tuple[int, int], ...] = ()
    #: The antenna separation in metres that this line's velocity fits use
    #: (#296), or None when it was never set: fits then use 0 m, today's
    #: zero-offset hyperbola. An imported line takes its header's (`Line.open`);
    #: a saved line takes only what was saved, so an existing project opens
    #: with every line as it was.
    antenna_sep_m: float | None = None
    #: The ground under this line's traces, or None when none was read (M20).
    ground: Ground | None = None

    @property
    def fit_antsep_m(self) -> float:
        """The separation this line's fits use: its own, 0 m when not set."""
        return self.antenna_sep_m or 0.0

    @property
    def velocity_from_fit(self) -> str | None:
        """The id of the one stored fit this line's velocity came from.

        Read-only: None unless the record is a single `fit` member that is
        still in `velocity_fits` with the same `fitted_at`.
        """
        source = self.velocity_source
        if source is None or source.method != METHOD_FIT or len(source.members) != 1:
            return None
        member = source.members[0]
        fit = self.velocity_fits.get(member.fit_id)
        if fit is None or not member.names(member.fit_id, fit):
            return None
        return member.fit_id

    @classmethod
    def open(cls, path: Path, placement: Placement, velocity: VelocityModel | None = None) -> Line:
        """Read the header and derive the trace count. Reads 1024 bytes plus
        a stat, regardless of file size (more only for a converted file's header
        text that runs past them: `read_header`). The antenna separation is the
        header's own when a DZT's header text records one (a converted file),
        else not set: no other format's header gives one yet."""
        path = Path(path)
        header = read_header(path)
        return cls(
            path=path,
            header=header,
            placement=placement,
            n_traces=trace_count(path, header),
            velocity=velocity,
            antenna_sep_m=header.antsep_m if isinstance(header, DztHeader) else None,
        )

    def load(self) -> list[Profile]:
        """Sample arrays, one Profile per channel. Cached."""
        stat = self.path.stat()
        return list(_load_profiles(str(self.path), stat.st_size, stat.st_mtime_ns))

    def distance_along(self) -> np.ndarray:
        return self.placement.distance_along(self.n_traces, self.header)

    def gap_flags(self) -> np.ndarray:
        """The gaps of this line's walked distance, one per step: the one source every
        drawing and measure takes its carries from (#263).

        A GPS line: `gap_steps(distance_along())`, where every step of a rejected window
        (`TrackPlacement.rejected_windows`, carry window or not) is an ordinary step:
        none is a gap, so the whole hatch closes, and a long step beside one is judged
        on its own. Any other line: all False. Raises `ValueError` where
        `distance_along()` does.
        """
        distance = self.distance_along()
        flags = np.zeros(max(distance.size - 1, 0), dtype=bool)
        placement = self.placement
        if not isinstance(placement, TrackPlacement):
            return flags
        ordinary = np.zeros(flags.size, dtype=bool)
        if self._has_rows():
            for first, last in placement.rejected_windows():
                ordinary[max(first, 0) : max(last, 0)] = True
        return gap_steps(distance, ordinary)

    def _has_rows(self) -> bool:
        """A GPS track with RTK and a wheel: the only line that has carry rows, and so
        the only one a saved `not_carries` pair changes anything on."""
        tpm = self.header.traces_per_metre
        return (
            isinstance(self.placement, TrackPlacement)
            and self.placement.anchor_on != ANCHOR_ALL
            and math.isfinite(tpm)
            and tpm > 0
        )

    def carries(self) -> tuple[Carry, ...]:
        """The rows of this line's carries, in trace order: one per hatch (#263).

        A hatch is a run of gap steps (`gap_steps`) over the walked distance with no
        window rejected; its row spans the anchor windows its steps fall in, and runs
        that share a window are one row. Empty for a line that is not placed by a GPS
        track, one with no wheel (traces per metre of 0 or less), and a track without
        RTK (`anchor_on` "all"). A row is `rejected` when all its windows are in
        `not_carries`, and `real` when all are in `real_carries` and it is not rejected.
        """
        placement = self.placement
        tpm = self.header.traces_per_metre
        if not isinstance(placement, TrackPlacement) or not self._has_rows():
            return ()
        rejected = set(placement.rejected_windows())
        if placement.not_carries:
            placement = dataclasses.replace(placement, not_carries=())
        steps = gap_steps(placement.distance_along(self.n_traces, self.header))
        windows = placement.windows()
        anchors = {f.trace: f for f in placement.placed_anchors()}
        real = set(self.real_carries)
        spans: list[tuple[int, int]] = []  # (first, last) indices into `windows`
        flagged = np.flatnonzero(steps)
        runs = np.split(flagged, np.flatnonzero(np.diff(flagged) > 1) + 1) if flagged.size else []
        for run in runs:
            s, e = int(run[0]), int(run[-1])
            hit = [k for k, (i, j) in enumerate(windows) if i <= e and j > s]
            if not hit:
                continue
            if spans and hit[0] <= spans[-1][1]:
                spans[-1] = (spans[-1][0], max(hit[-1], spans[-1][1]))
            else:
                spans.append((hit[0], hit[-1]))
        out = []
        for lo, hi in spans:
            row = windows[lo : hi + 1]
            gps = sum(
                math.hypot(anchors[j].x - anchors[i].x, anchors[j].y - anchors[i].y) for i, j in row
            )
            first, last = row[0][0], row[-1][1]
            is_rejected = all(w in rejected for w in row)
            out.append(
                Carry(
                    first,
                    last,
                    gps,
                    (last - first) / tpm,
                    row,
                    is_rejected,
                    not is_rejected and all(w in real for w in row),
                )
            )
        return tuple(out)

    def measuring_axis(self) -> MeasuringAxis:
        """Metres along the line as fits, the tracer and migration measure them (#262).

        A GPS line on True distance: the wheel, with each carry (a gap of
        `gap_flags()`) kept at its GPS length and flagged. A GPS line set to
        Even: the plain wheel from its first distance, the same way, no carries.
        A GPS line with no usable traces per metre: its GPS distance, gaps as
        carries, `by_gps`. Any other line: `distance_along()`, already the wheel.
        Raises `ValueError` where `distance_along()` does.
        """
        distance = self.distance_along()
        placement = self.placement
        if not isinstance(placement, TrackPlacement):
            return MeasuringAxis(distance, np.zeros(max(distance.size - 1, 0), dtype=bool))
        tpm = float(self.header.traces_per_metre)
        if not (math.isfinite(tpm) and tpm > 0):
            return MeasuringAxis(distance, self.gap_flags(), by_gps=True)
        n = distance.size
        if placement.even:
            start = distance[0] if n else 0.0
            plain = start + walk_sign(distance) * np.arange(n) / tpm
            return MeasuringAxis(plain, np.zeros(max(n - 1, 0), dtype=bool))
        wheel = wheel_with_carries(distance, tpm, self.gap_flags())
        if wheel is None:  # under 2 traces, or a distance not finite: measured as placed
            return MeasuringAxis(distance, np.zeros(max(n - 1, 0), dtype=bool))
        metres, carries = wheel
        return MeasuringAxis(metres, carries)

    def ruled(self, grid: Grid | None) -> RuledLine | None:
        """The line on its grid's ruler (spec §4.1), or None where it has none.

        A tape line: as placed (`grid` is not needed). A GPS line placed in `grid`: its
        traces' metres along the axis it runs along, kept from turning back
        (`monotonic_along`); None without that grid, with fewer than 2 traces, or at an
        angle to both axes. Carries are those of `gap_flags()`; a GPS line set to
        Even is spread evenly between its ends. Raises `ValueError` where
        `distance_along()` does.
        """
        placement = self.placement
        if isinstance(placement, GridPlacement):
            return RuledLine(
                placement.axis,
                placement.direction,
                placement.offset,
                self.distance_along(),
                np.zeros(max(self.n_traces - 1, 0), dtype=bool),
            )
        if not isinstance(placement, TrackPlacement):
            return None
        if grid is None or grid.id != placement.grid_id or self.n_traces < 2:
            return None
        local = grid.to_local(self.trace_coords({grid.id: grid}))
        run = grid_run(local)
        if run.axis is None:
            return None
        along = local[:, 1] if run.axis == "y" else local[:, 0]
        distance = monotonic_along(along, run.direction)
        carries = self.gap_flags()
        if placement.even:
            distance = np.linspace(distance[0], distance[-1], distance.size)
            carries = np.zeros(carries.size, dtype=bool)
        return RuledLine(run.axis, run.direction, run.offset, distance, carries)

    def end_runs(self) -> tuple[float, float]:
        """Metres placed before the first anchor and after the last (a GPS line only)."""
        placement = self.placement
        if not isinstance(placement, TrackPlacement):
            raise TypeError("only a GPS line has end runs")
        return placement.end_runs(self.n_traces, self.header)

    def trace_coords(self, frames: Mapping[str, Grid]) -> np.ndarray:
        return self.placement.trace_coords(self.n_traces, self.header, frames)

    def kept_index(self) -> np.ndarray:
        """Original numbers of the traces that are not trimmed, ascending."""
        return kept_index(self.n_traces, self.trims)

    def trimmed_traces(self) -> frozenset[int]:
        """Original numbers of the trimmed traces."""
        return frozenset(i for t in self.trims for i in range(t.first, t.last + 1))

    def distance_along_kept(self) -> np.ndarray:
        return self.distance_along()[self.kept_index()]

    def trace_coords_kept(self, frames: Mapping[str, Grid]) -> np.ndarray:
        return self.trace_coords(frames)[self.kept_index()]

    def trace_local_kept(self) -> np.ndarray | None:
        """The kept traces in their grid's own metres, or None for a line not
        placed in a grid (a GPS line has only world coordinates). Slices bin
        these, not the world coordinates, for a grid line (#269)."""
        placement = self.placement
        if not isinstance(placement, GridPlacement):
            return None
        return placement.trace_local(self.n_traces, self.header)[self.kept_index()]


@dataclass
class Site:
    grids: list[Grid] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    stacks: dict[str, Any] = field(default_factory=dict)
    #: Named stacks, saved as (step, params, enabled) dicts -- the same
    #: shape `StepStack.to_dicts()` produces -- so applying one is a plain
    #: `StepStack.from_dicts()` with no extra conversion. Keyed by name,
    #: not by line: unlike `stacks`, a preset is not tied to any one line.
    presets: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: Cube recipes, keyed by cube id, each pointing at a `.npz` beside the
    #: survey file. Plain dicts for the same reason `presets` are: the JSON
    #: is the definition, and the array it names is derived and rebuildable.
    #: Each record's keys, split into two halves:
    #:
    #: * What the cube IS -- change any of these and the array changes:
    #:   `grid_id` (the Grid the cube's frame was built over), `preset`
    #:   (the name of the preset applied before binning), `transform` (the
    #:   amplitude transform, e.g. "amp_envelope", or "none"), `cell` (the
    #:   frame's cell size in metres), `lines` (the line keys actually
    #:   binned, in survey order), `z` (`{"t0_ns", "t1_ns", "dz_ns"}`, the
    #:   axis the cube was built over), and `array` (the path to the
    #:   `.npz`, relative to the survey file).
    #: * How it was BEING READ -- changes no pixel in the cube: `view`, the
    #:   `ViewSettings` (`nsgeo_qgis.slice_export`) the reader had on
    #:   screen when the cube was saved: thickness, step, the interpolation
    #:   (method, max distance, X and Y smoothing; `radius_m` is still
    #:   written for 0.2.0's reader), palette, stretch, and whether coverage
    #:   was showing.
    #:
    #: `nsgeo_qgis.slice_export.cube_record` is this shape's one writer.
    #:
    #: Unlike every line path elsewhere in a Site, `save_site` does not
    #: route a record's `array` through `project.line_key` -- it writes
    #: `site.cubes` verbatim. `line_key` is what keeps a line's path
    #: relative and inside the project tree (and rejects an absolute path
    #: unless the caller opts in); bypassing it means an absolute `array`
    #: path would round-trip silently and make the survey file
    #: non-portable. `cube_record` routes `array` through `line_key`
    #: itself, on the way in, so every record this Site ever holds is
    #: already portable by the time `save_site` sees it.
    cubes: dict[str, dict[str, Any]] = field(default_factory=dict)

    #: Each grid's remembered slice source, keyed by grid id:
    #: `{"preset": str, "lines": [line keys] | None, "gain": float}`. Every
    #: key is optional. `lines: None` means "every line on the grid", so
    #: lines imported later are picked up. Written only by the user's own
    #: choice (never by an automatic first preparation).
    slice_sources: dict[str, dict[str, Any]] = field(default_factory=dict)

    #: The site view's remembered choices:
    #: `{"grids": [grid ids], "transform": str, "normalisation": str}`.
    #: Every key is optional; a missing key is the default.
    site_view: dict[str, Any] = field(default_factory=dict)

    #: How each slice scope is coloured (#180), keyed `"grid"` (This grid)
    #: and `"site"` (Whole site): `{"own": bool, "style": str}`. `own` is
    #: True when the slice uses the user's own QGIS symbology rather than
    #: the plugin's palette and stretch; `style` is that symbology as QGIS
    #: style XML, kept while `own` is off so switching back restores it.
    #: Every key is optional; a missing key is the default (plugin colours).
    slice_colours: dict[str, dict[str, Any]] = field(default_factory=dict)

    #: The preset each import last chose (#129): `{"grids": {grid_id: name |
    #: None}, "site": name | None}`, both keys optional. Kept apart from
    #: `slice_sources` so it never moves a surface's staleness.
    import_presets: dict[str, Any] = field(default_factory=dict)

    #: What `load_site` changed so the project could open: one plain-language
    #: note per processing step it turned off, reset or removed. A fact about
    #: this load only, so it is never saved.
    load_notes: list[str] = field(default_factory=list)

    #: The line and mag keys `load_site` changed because their files were
    #: found in a new place (#317): old key -> new key. A fact about this load
    #: only, like `load_notes`, so it is never saved; a front end uses it to
    #: move anything else it keeps under the old key (the plugin's picks).
    relocated_keys: dict[str, str] = field(default_factory=dict)

    #: Cuts drawn on the grids, in drawing order. Each is keyed `cut:<id>`
    #: and lives apart from `lines`, so line-only code never sees one.
    cuts: list[Cut] = field(default_factory=list)

    #: Magnetometer files, at most one per mag grid. Like a line, a
    #: `MagFile` is identity-equal and names its file on disk.
    mag_files: list[MagFile] = field(default_factory=list)

    #: The setup the next import starts from (the author's last choice).
    mag_setup: MagSetup | None = None

    #: The Mag panel's remembered choices: `{"scope": "grid" | "site",
    #: "grid": a mag grid id, "cell": metres, "finish": {"method",
    #: "max_distance_spacings", "smooth_x_m", "smooth_y_m"}, "palette": str}`.
    #: Every key is optional; a missing key is the default.
    mag_view: dict[str, Any] = field(default_factory=dict)

    #: Each mag grid's processing steps, as (step, params, enabled) dicts,
    #: keyed by grid id. A grid with no entry has the default stack
    #: (`default_mag_stack`). Re-run on the file's readings each time; the
    #: raw file is never rewritten.
    mag_stacks: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: Named mag stacks, kept apart from `presets` so a GPR menu never lists one.
    mag_presets: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: The site's PINNED CRS (P9, R9): the file's `"crs"`, the CRS fixed when
    #: the site gained its first GPS line, or one set on a grid-free site.
    #: Never copied from a grid on load. `effective_crs()` is the answer to ask.
    crs: str | None = None

    def has_gps_lines(self) -> bool:
        return any(isinstance(ln.placement, TrackPlacement) for ln in self.lines)

    def effective_crs(self) -> str | None:
        """The pinned CRS, else the first grid's, else None."""
        if self.crs is not None:
            return self.crs
        return self.grids[0].crs if self.grids else None

    @property
    def frames(self) -> dict[str, Grid]:
        return {g.id: g for g in self.grids}

    def validate(self) -> None:
        """Fail loudly on structural problems rather than at render time."""
        ids = [g.id for g in self.grids]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate grid ids: {sorted(dupes)}")
        known = set(ids)
        mag_grids = {g.id for g in self.grids if g.instrument == "mag"}
        site_crs = self.effective_crs()
        for line in self.lines:
            grid_id = getattr(line.placement, "grid_id", None)
            if grid_id is not None and grid_id not in known:
                raise ValueError(f"line {line.path.name} references unknown grid {grid_id!r}")
            if grid_id in mag_grids:
                raise ValueError(
                    f"line {line.path.name} is on grid {grid_id!r}, which is a magnetometer grid"
                )
            if isinstance(line.placement, TrackPlacement):
                placed = line.placement.crs
                if site_crs is None:
                    raise ValueError(
                        f"line {line.path.name} is placed in {placed}, but the site has no CRS"
                    )
                if placed != site_crs:
                    raise ValueError(
                        f"line {line.path.name} is placed in {placed}, "
                        f"but the site is in {site_crs}"
                    )
        cut_ids = [c.id for c in self.cuts]
        cut_dupes = {i for i in cut_ids if cut_ids.count(i) > 1}
        if cut_dupes:
            raise ValueError(f"duplicate cut ids: {sorted(cut_dupes)}")
        for cut in self.cuts:
            if cut.grid_id not in known:
                raise ValueError(f"cut {cut.name!r} references unknown grid {cut.grid_id!r}")
            if cut.grid_id in mag_grids:
                raise ValueError(
                    f"cut {cut.name!r} is on grid {cut.grid_id!r}, which is a magnetometer grid"
                )
        for grid_id in self.mag_stacks:
            if grid_id not in mag_grids:
                raise ValueError(
                    f"grid {grid_id!r} has magnetometer steps but is not a magnetometer grid"
                )
        per_grid: dict[str, int] = {}
        for mag in self.mag_files:
            if mag.grid_id not in known:
                raise ValueError(
                    f"mag file {mag.path.name} references unknown grid {mag.grid_id!r}"
                )
            if mag.grid_id not in mag_grids:
                raise ValueError(
                    f"mag file {mag.path.name} is on grid {mag.grid_id!r}, which is a GPR grid"
                )
            per_grid[mag.grid_id] = per_grid.get(mag.grid_id, 0) + 1
        for grid_id, n in per_grid.items():
            if n > 1:
                raise ValueError(f"grid {grid_id!r} holds {n} mag files; a mag grid holds one")
