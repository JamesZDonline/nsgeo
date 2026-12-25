"""Elevation: each grid's setting and the ground stored under its lines.

Holds `Elevation`, which `SiteSession.__init__` builds and keeps as
`session.elevation`. It is what writes a grid's `ElevationSetting` and its
lines' `Ground` (`apply`, `put_back`), and the only place that says whether a
line's stored ground still belongs to it (`state`, `ground`, `elevation_at`).
`read` works a grid's ground out without storing it, and `follow` reads it again
for the lines a change has moved: the session calls it wherever placements
change, before it says they did. A raster is read through
the opener `set_raster_opener` was given (the plugin gives it
`elevation_rasters.open_raster`), so no raster class is imported here; GPS
altitude needs none.

A change swaps the grid and line objects in place and is announced on the
session's `elevation_changed` alone: nothing moved, so no `grids_changed` or
`lines_changed`, and no cube is rebuilt.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from nsgeo.elevation import GPS, RASTER, ElevationSetting, Ground, ground_stamp
from nsgeo.geometry import Grid, GridPlacement, TrackPlacement
from nsgeo.ground import GroundRead, RasterReader, read_grounds
from nsgeo.model import Line, Site

from nsgeo_qgis.line_edit import CHANGED_ELSEWHERE, REMOVED, Skipped
from nsgeo_qgis.log import log as _log

if TYPE_CHECKING:
    from nsgeo_qgis.session import SiteSession

RasterOpener = Callable[[ElevationSetting], "RasterReader | None"]


@dataclasses.dataclass(frozen=True)
class ElevationOutcome:
    """What `Elevation.apply` or `put_back` did, by grid id."""

    changed: tuple[str, ...]
    skipped: tuple[Skipped, ...]
    #: The changed grids' settings before and after.
    before: Mapping[str, ElevationSetting | None]
    after: Mapping[str, ElevationSetting | None]
    #: For each changed grid, the ground each line whose ground changed had, by line key.
    grounds_before: Mapping[str, Mapping[str, Ground | None]]


class Elevation:
    """Elevation settings and stored ground.

    One per session, held as `session.elevation`; see the module docstring.
    """

    def __init__(
        self,
        session: SiteSession,
        *,
        require_site: Callable[[], Site],
        mark_dirty: Callable[[], None],
        replace_line: Callable[[str, Line], None],
    ) -> None:
        self._session = session
        self._require_site = require_site
        self._mark_dirty = mark_dirty
        self._replace_line = replace_line
        self._opener: RasterOpener | None = None
        #: `state` and `ground` worked out per line object, used again only while the
        #: line and its grid are the very same objects (as `SiteSession.ruled_for`).
        self._known: dict[int, tuple[Line, Grid | None, str, np.ndarray | None]] = {}

    def set_raster_opener(self, opener: RasterOpener) -> None:
        self._opener = opener

    def forget(self) -> None:
        """Drop what was worked out for a site that is closing."""
        self._known.clear()

    # ---- what is stored -----------------------------------------------------
    def setting(self, grid_id: str) -> ElevationSetting | None:
        return self._session.grid(grid_id).elevation

    def is_on(self, grid_id: str) -> bool:
        setting = self.setting(grid_id)
        return setting is not None and setting.on

    def state(self, key: str) -> str:
        """Where the line's ground stands. "off": its grid is not ticked. "moved": the
        stored ground was read with the line elsewhere, or with other settings. "none":
        there is no ground under any trace. "on": there is a ground, its own."""
        return self._look(key)[0]

    def ground(self, key: str) -> np.ndarray | None:
        """Meters per original trace, NaN where there is none; None unless `state`
        is "on". The array is read-only."""
        return self._look(key)[1]

    def elevation_at(self, key: str, trace: int, time_ns: float) -> float | None:
        """The elevation of `time_ns` under `trace`, or None where there is no ground."""
        ground = self.ground(key)
        if ground is None or not 0 <= trace < ground.size or not np.isfinite(ground[trace]):
            return None
        try:
            velocity = self._session.resolved_velocity(key)
        except ValueError:
            return None  # no velocity: the header states no dielectric
        return float(ground[trace] - velocity.depth_at(np.array([time_ns], dtype=float))[0])

    def velocity_problem(self, grid_id: str) -> str:
        """Why the grid's box cannot be ticked for want of a velocity; "" when it
        can, which includes a grid with no lines yet."""
        if not self._session.keys_on_grid(grid_id):
            return ""
        try:
            self._session.grid_depth_velocity(grid_id)
        except KeyError as exc:
            return str(exc.args[0])
        return ""

    def _look(self, key: str) -> tuple[str, np.ndarray | None]:
        line = self._session.line_for_key(key)
        grid = self._session.grid_for_line(line)
        kept = self._known.get(id(line))
        if kept is not None and kept[0] is line and kept[1] is grid:
            return kept[2], kept[3]
        state, values = self._work_out(line, grid)
        if len(self._known) >= 2 * len(self._require_site().lines) + 8:
            self._known.clear()
        self._known[id(line)] = (line, grid, state, values)
        return state, values

    def _work_out(self, line: Line, grid: Grid | None) -> tuple[str, np.ndarray | None]:
        setting = grid.elevation if grid is not None else None
        if setting is None or not setting.on:
            return "off", None
        stored = line.ground
        if stored is None:
            return "none", None
        if stored.stamp != ground_stamp(line, self._require_site().frames, setting):
            return "moved", None
        if not stored.runs:
            return "none", None
        values = stored.at_traces()
        values.setflags(write=False)
        return "on", values

    # ---- reading ------------------------------------------------------------
    def read(
        self,
        grid_id: str,
        setting: ElevationSetting,
        placements: Mapping[str, GridPlacement | TrackPlacement] | None = None,
    ) -> dict[str, GroundRead] | None:
        """The ground `setting` gives each line on `grid_id`, with `placements`
        standing in for the lines' own; nothing is stored. None when the raster is
        not loaded."""
        self._require_gpr(grid_id)
        return self._read(setting, self._lines_on(grid_id, placements or {}))

    def _read(
        self, setting: ElevationSetting, lines: Mapping[str, Line]
    ) -> dict[str, GroundRead] | None:
        reader = None
        if setting.source == RASTER:
            reader = self._opener(setting) if self._opener is not None else None
            if reader is None:
                return None
        return read_grounds(lines, self._require_site().frames, setting, reader)

    def _require_gpr(self, grid_id: str) -> Grid:
        grid = self._session.grid(grid_id)
        if grid.instrument != "gpr":
            raise ValueError(f"grid {grid_id!r} is a magnetometer grid; it has no elevation")
        return grid

    def _lines_on(
        self, grid_id: str, placements: Mapping[str, GridPlacement | TrackPlacement]
    ) -> dict[str, Line]:
        lines = {}
        for key in self._session.keys():  # noqa: SIM118 -- SiteSession.keys(), not a dict
            line = self._session.line_for_key(key)
            if key in placements:
                line = dataclasses.replace(line, placement=placements[key])
            if line.placement.grid_id == grid_id:
                lines[key] = line
        return lines

    def _grounds(
        self, grid_id: str, setting: ElevationSetting, keys: list[str] | None = None
    ) -> dict[str, Ground]:
        """What storing `setting` would give the grid's lines (`keys` of them, or all),
        by key; empty when the raster is not loaded."""
        lines = self._lines_on(grid_id, {})
        if keys is not None and setting.source == RASTER:
            # A raster's ground is each line's own; GPS fills one line from another.
            lines = {key: lines[key] for key in keys}
        reads = self._read(setting, lines)
        if reads is None:
            return {}
        frames = self._require_site().frames
        out = {}
        for key in reads if keys is None else keys:
            line = self._session.line_for_key(key)
            stamp = ground_stamp(line, frames, setting)
            out[key] = Ground.build(reads[key].values, reads[key].filled, setting.source, stamp)
        return out

    def _stale(
        self,
        grid_id: str,
        setting: ElevationSetting,
        held: Mapping[str, Ground | None] | None = None,
    ) -> list[str]:
        """The lines on `grid_id` to read again for `setting`: those whose ground, in
        `held` or else stored, is missing or was read for something else; on a GPS
        grid, where one line fills another, every line."""
        keys = self._session.keys_on_grid(grid_id)
        if setting.source == GPS:
            return keys
        frames = self._require_site().frames
        stale = []
        for key in keys:
            line = self._session.line_for_key(key)
            ground = held[key] if held is not None and key in held else line.ground
            if ground is None or ground.stamp != ground_stamp(line, frames, setting):
                stale.append(key)
        return stale

    # ---- following a move ---------------------------------------------------
    def follow(self, grid_ids: Iterable[str | None]) -> str:
        """Read the ground again after lines on `grid_ids` moved, joined or left: for each
        ticked grid, of the lines that no longer match their stamp, or on a GPS grid,
        where one line fills another, of every line.

        Returns what to tell the user of the lines that could not be read, or "".
        Emits nothing and never raises: it is called between a change and the signal
        that announces it, which must follow."""
        frames = self._require_site().frames
        said = []
        for grid_id in dict.fromkeys(grid_ids):
            # A line may be in no grid, or name one the site does not have.
            grid = frames.get(grid_id) if grid_id is not None else None
            if grid is None:
                continue
            setting = grid.elevation
            if grid.instrument != "gpr" or setting is None or not setting.on:
                continue
            stale = self._stale(grid_id, setting)
            if not stale:
                continue
            try:
                grounds = self._grounds(grid_id, setting, stale)
            except Exception as exc:  # noqa: BLE001 -- see the docstring
                said.append(
                    f"Could not read {self._source_name(setting)} ({exc}), so "
                    f"{self._left_out(stale)} left out of the elevation view."
                )
                continue
            if not grounds:
                they = "they are" if len(stale) > 1 else "it is"
                said.append(
                    f"Load {self._source_name(setting)} to read the ground of "
                    f"{self._named(stale)}; until then {they} left out of the elevation view."
                )
                continue
            for key, ground in grounds.items():
                line = self._session.line_for_key(key)
                if line.ground != ground:
                    self._replace_line(key, dataclasses.replace(line, ground=ground))
        return " ".join(said)

    def _source_name(self, setting: ElevationSetting) -> str:
        return setting.raster_name or Path(setting.raster_path).name or "the raster"

    def _named(self, keys: list[str]) -> str:
        """ "2 moved lines (L01, L02)". A line never read is not called moved."""
        lines = [self._session.line_for_key(key) for key in keys]
        labels = ", ".join(line.placement.label or line.path.stem for line in lines)
        noun = "moved line" if all(line.ground is not None for line in lines) else "line"
        return f"{len(keys)} {noun}{'s' if len(keys) > 1 else ''} ({labels})"

    def _left_out(self, keys: list[str]) -> str:
        return f"{self._named(keys)} {'are' if len(keys) > 1 else 'is'}"

    # ---- writing ------------------------------------------------------------
    def apply(
        self,
        wanted: Mapping[str, ElevationSetting],
        seen: Mapping[str, ElevationSetting | None],
    ) -> ElevationOutcome:
        """Store each grid's setting in `wanted`, and read its lines' ground when the
        box is on and the source can be read; otherwise the stored ground stays.

        A grid that is gone, or whose setting is no longer the one in `seen`, is
        skipped and named. Everything is read before anything is written, so a failed
        read leaves the site as it was. One dirty mark and one `elevation_changed`,
        and neither when nothing changes. `ValueError` for a magnetometer grid."""
        self._require_site()
        settings: dict[str, ElevationSetting | None] = {}
        grounds: dict[str, dict[str, Ground]] = {}
        skipped = []
        for grid_id, setting in wanted.items():
            try:
                grid = self._session.grid(grid_id)
            except KeyError:
                skipped.append(Skipped(grid_id, grid_id, REMOVED))
                continue
            self._require_gpr(grid_id)
            if grid.elevation != seen.get(grid_id):
                skipped.append(Skipped(grid_id, grid_id, CHANGED_ELSEWHERE))
                continue
            settings[grid_id] = setting
            grounds[grid_id] = self._grounds(grid_id, setting) if setting.on else {}
        return self._write(settings, grounds, tuple(skipped))

    def put_back(self, done: ElevationOutcome) -> ElevationOutcome:
        """Undo an `apply`: each grid's setting and stored ground as they were. A grid
        whose setting has changed since is skipped and named. A line that has moved
        or joined since is read again rather than given a ground that is not its own,
        or keeps a record its stamp leaves out when the raster is not loaded; on a
        GPS grid every line is read again, since one line fills another."""
        self._require_site()
        settings: dict[str, ElevationSetting | None] = {}
        grounds: dict[str, dict[str, Ground | None]] = {}
        skipped = []
        for grid_id in done.changed:
            try:
                grid = self._session.grid(grid_id)
            except KeyError:
                skipped.append(Skipped(grid_id, grid_id, REMOVED))
                continue
            if grid.elevation != done.after[grid_id]:
                skipped.append(Skipped(grid_id, grid_id, CHANGED_ELSEWHERE))
                continue
            setting = settings[grid_id] = done.before[grid_id]
            on_grid = self._session.keys_on_grid(grid_id)
            old = {
                key: ground
                for key, ground in done.grounds_before[grid_id].items()
                if key in on_grid
            }
            if setting is not None and setting.on:
                stale = self._stale(grid_id, setting, old)
                if stale:
                    try:
                        old.update(self._grounds(grid_id, setting, stale))
                    except Exception as exc:  # noqa: BLE001 -- putting back must not fail on a raster
                        _log(f"could not read the ground of grid {grid_id!r} again: {exc}")
            grounds[grid_id] = old
        return self._write(settings, grounds, tuple(skipped))

    def _write(
        self,
        settings: Mapping[str, ElevationSetting | None],
        grounds: Mapping[str, Mapping[str, Ground | None]],
        skipped: tuple[Skipped, ...],
    ) -> ElevationOutcome:
        site = self._require_site()
        changed = []
        before: dict[str, ElevationSetting | None] = {}
        after: dict[str, ElevationSetting | None] = {}
        grounds_before: dict[str, dict[str, Ground | None]] = {}
        for grid_id, setting in settings.items():
            grid = self._session.grid(grid_id)
            lines = {key: self._session.line_for_key(key) for key in grounds[grid_id]}
            differing = {
                key: line for key, line in lines.items() if line.ground != grounds[grid_id][key]
            }
            if grid.elevation == setting and not differing:
                continue
            changed.append(grid_id)
            before[grid_id], after[grid_id] = grid.elevation, setting
            grounds_before[grid_id] = {key: line.ground for key, line in differing.items()}
            # Swapped in place: `replace_grid` would re-register every line and say
            # that the grid moved, which would rebuild cubes.
            site.grids[site.grids.index(grid)] = dataclasses.replace(grid, elevation=setting)
            for key, line in differing.items():
                self._replace_line(key, dataclasses.replace(line, ground=grounds[grid_id][key]))
        if changed:
            self._mark_dirty()
            self._session.elevation_changed.emit()
        return ElevationOutcome(tuple(changed), skipped, before, after, grounds_before)
