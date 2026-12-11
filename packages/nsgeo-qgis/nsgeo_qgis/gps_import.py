"""Planning an Import GPS lines table (M17a, #134). No Qt and no qgis.

Each radar file with a GPS log becomes one row: a DZT's DZG, a MALÅ line's
.cor, a SEG-Y's trace positions (radar formats spec §16). The line is placed
along the RTK track, or along every fix for a log without RTK, at travel_shift
0, with the counts the dialog shows, or a refusal in the dialog's own words.
The shift is applied at Import, to every ready row (`shifted_lines`). The
projection, the "already in the site" test and the "can this CRS place that
spot" test are injected, so all of it runs in the Qt-free tier.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from nsgeo.geometry import (
    ANCHOR_ALL,
    ANCHOR_RTK,
    END_LIMIT_M,
    Bridge,
    Grid,
    GridRun,
    ToXY,
    TrackPlacement,
    anchor_rule,
    gps_length_note,
    grid_run,
    metres_outside,
    track_from_log,
)
from nsgeo.io import (
    NO_GPS_FORMAT,
    RTK_FIXED,
    DzgError,
    DzgLog,
    NoGpsLog,
    RadarFileError,
    UnsupportedFormat,
    format_for,
    read_gps,
    read_header,
    trace_count,
)
from nsgeo.io import gps_formats as _gps_formats
from nsgeo.model import Line

from nsgeo_qgis.lookup import sort_files

NO_DZG = "no DZG beside it"
# NO_GPS_FORMAT (a format with no GPS source, DT1) now lives in nsgeo.io; it is
# imported above, so `gps_import.NO_GPS_FORMAT` still names it.
#: The lesser file of a MALÅ pair chosen in GPS mode (spec §14, §16).
SAME_TRACES = "the same traces as {best}, which is also chosen"
NO_RTK = "no RTK fix: placed on its {n} GPS fixes as recorded"
NO_RTK_SMOOTHED = "no RTK fix: placed on its {n} GPS fixes, smoothed over {m:g} m"
ALREADY_IN_SITE = "already in the site"
OUTSIDE = "outside {gid}"
OUTSIDE_CRS = "outside what {crs} can place"
#: A line without RTK among RTK lines, handed on to the Grid page (M17d).
LOST_RTK = "no RTK fix, where other lines have one: handed on to Grid"
#: The GPS page's Place by values: an RTK line, and the two choices for a line
#: without RTK (also the value shown for a file GPS cannot place).
PLACE_RTK = "GPS"
PLACE_FIXES = "GPS fixes"
PLACE_GRID = "Grid"
#: A stretch outside the grid shorter than this is not worth a line (metres).
OUTSIDE_NOTE_M = 0.05


@dataclass(frozen=True)
class GpsImportResult:
    """What the GPS page did at Import, for the hand-on to the Grid page: the
    grid, every path the page held (its order), each imported line's
    `trace_coords`, and the refused paths that are neither already in the site
    nor outside the grid (in file order)."""

    grid_id: str
    order: list[Path]
    placed: dict[Path, np.ndarray]
    leftovers: list[Path]


@dataclass(frozen=True)
class GpsRow:
    path: Path
    line: Line | None  # placed at travel_shift 0; None when refused
    n_traces: int | None
    n_fixes: int
    n_fixed: int
    bridges: tuple[Bridge, ...]
    end_runs: tuple[float, float]
    refusal: str | None  # None when ready
    #: Facts for a ready row: placed without RTK, the GPS and wheel lengths apart.
    notes: tuple[str, ...] = ()
    #: The placement's `anchor_on` (ANCHOR_RTK or ANCHOR_ALL) for a row that was
    #: placed, ready or refused afterwards; None when nothing was placed.
    anchor_on: str | None = None

    @property
    def without_rtk_m(self) -> float:
        return sum(b.metres for b in self.bridges)


def _first_anchor(log: DzgLog) -> tuple[float, float] | None:
    """(lon, lat) of the first fix the line will be placed by: the first RTK fix
    when the log has two, else the first fix with a position."""
    rtk = anchor_rule(log) == ANCHOR_RTK
    for f in log.fixes:
        if (not rtk or f.quality == RTK_FIXED) and math.isfinite(f.lat) and math.isfinite(f.lon):
            return f.lon, f.lat
    return None


def _log_for(path: Path) -> DzgLog | None:
    """The file's GPS log, or None when it has none or it cannot be read."""
    try:
        header = read_header(path)
        return read_gps(path, header, trace_count(path, header))
    except (RadarFileError, DzgError, OSError):
        return None


def first_fixed_lonlat(path: Path) -> tuple[float, float] | None:
    """(lon, lat) of the first fix the file's line would be placed by, or None
    when it has no GPS log, the log cannot be read, or it has no position."""
    log = _log_for(Path(path))
    return None if log is None else _first_anchor(log)


def gps_file_filter() -> str:
    """GPS mode's picker filter: the formats with a GPS source, together and one
    by one, then all files (spec §16)."""

    def globs(extensions: Sequence[str]) -> str:
        return " ".join(f"*{e} *{e.upper()}" for e in extensions)

    formats = _gps_formats()
    every = [e for fmt in formats for e in fmt.extensions]
    parts = [f"All GPS radar files ({globs(every)})"]
    parts += [f"{fmt.name} ({globs(fmt.extensions)})" for fmt in formats]
    parts.append("All files (*)")
    return ";;".join(parts)


def _refused(
    path: Path,
    reason: str,
    n_traces: int | None = None,
    log: DzgLog | None = None,
) -> GpsRow:
    return GpsRow(
        path=path,
        line=None,
        n_traces=n_traces,
        n_fixes=0 if log is None else len(log.fixes),
        n_fixed=0 if log is None else log.n_fixed,
        bridges=(),
        end_runs=(0.0, 0.0),
        refusal=reason,
    )


def _plan_one(
    path: Path,
    to_xy: ToXY,
    crs: str,
    taken: Callable[[Path], bool],
    usable: Callable[[float, float], bool],
    smooth_m: float = 0.0,
) -> GpsRow:
    try:
        header = read_header(path)
        n_traces = trace_count(path, header)
    except (RadarFileError, OSError) as exc:
        return _refused(path, f"could not read it: {exc}")
    try:
        log = read_gps(path, header, n_traces)
    except NoGpsLog as exc:
        return _refused(path, str(exc), n_traces)
    except UnsupportedFormat:
        return _refused(path, NO_GPS_FORMAT, n_traces)
    except (RadarFileError, DzgError, OSError) as exc:
        return _refused(path, f"could not read it: {exc}", n_traces)
    # Where the line starts decides whether `crs` can place it, asked before
    # anything is projected: a transform that fails point by point would
    # otherwise make the anchors vanish and the row read "no RTK-fixed position".
    first = _first_anchor(log)
    if first is not None and not usable(first[0], first[1]):
        return _refused(path, OUTSIDE_CRS.format(crs=crs), n_traces, log)
    try:
        placement = track_from_log(log, to_xy, crs, label=path.stem, smooth_m=smooth_m)
    except ValueError as exc:
        return _refused(path, str(exc), n_traces, log)
    notes: list[str] = []
    if placement.anchor_on != ANCHOR_RTK:
        n = len(placement.anchors())
        notes.append(
            NO_RTK_SMOOTHED.format(n=n, m=placement.smooth_m)
            if placement.smooth_m > 0
            else NO_RTK.format(n=n)
        )
    length = gps_length_note(log, to_xy, header)
    if length is not None:
        notes.append(length)
    bridges = placement.bridges()
    end_runs = placement.end_runs(n_traces, header)
    if taken(path):
        # Planned, then refused: the row still shows its counts and ends.
        return GpsRow(
            path=path,
            line=None,
            n_traces=n_traces,
            n_fixes=len(log.fixes),
            n_fixed=log.n_fixed,
            bridges=bridges,
            end_runs=end_runs,
            refusal=ALREADY_IN_SITE,
            notes=tuple(notes),
            anchor_on=placement.anchor_on,
        )
    return GpsRow(
        path=path,
        line=Line.open(path, placement),
        n_traces=n_traces,
        n_fixes=len(log.fixes),
        n_fixed=log.n_fixed,
        bridges=bridges,
        end_runs=end_runs,
        refusal=None,
        notes=tuple(notes),
        anchor_on=placement.anchor_on,
    )


def plan_gps_rows(
    paths: Sequence[Path],
    to_xy: ToXY,
    crs: str,
    taken: Callable[[Path], bool],
    usable: Callable[[float, float], bool],
    smooth_m: float = 0.0,
) -> list[GpsRow]:
    """One row per path, in the order given. `taken(path)` says the file is
    already a line of the site; `usable(lon, lat)` says `crs` can place that
    spot (asked at each row's first anchor). `smooth_m` smooths the lines
    placed without RTK. Of a MALÅ pair, only the best readable file is kept."""
    rows = [_plan_one(Path(p), to_xy, crs, taken, usable, smooth_m) for p in paths]
    return _prefer(rows)


def _prefer(rows: list[GpsRow]) -> list[GpsRow]:
    """The registry's `prefer` rule (spec §14) in GPS mode: of one stem in one
    folder chosen in more than one preferred extension, the best that read is
    kept and the others are refused as the same traces."""
    groups: dict[tuple[str, Path, str], list[int]] = {}
    for i, row in enumerate(rows):
        try:
            fmt = format_for(row.path)
        except UnsupportedFormat:
            continue
        if row.path.suffix.lower() in fmt.prefer and row.n_traces is not None:
            groups.setdefault((fmt.name, row.path.parent, row.path.stem), []).append(i)
    out = list(rows)
    for (name, _, _), members in groups.items():
        if len(members) < 2:
            continue
        prefer = next(f.prefer for f in _gps_formats() if f.name == name)
        best = min(members, key=lambda i: prefer.index(rows[i].path.suffix.lower()))
        for i in members:
            if i != best:
                out[i] = dataclasses.replace(
                    rows[i], line=None, refusal=SAME_TRACES.format(best=rows[best].path.name)
                )
    return out


def shifted_lines(rows: Sequence[GpsRow], metres: float, grid_id: str | None = None) -> list[Line]:
    """The ready rows' lines with `travel_shift` set to `metres`, and, when
    `grid_id` is given, `grid_id` set on each placement."""
    out: list[Line] = []
    for row in rows:
        if row.line is None:
            continue
        changes: dict[str, object] = {"travel_shift": float(metres)}
        if grid_id is not None:
            changes["grid_id"] = grid_id
        placement = dataclasses.replace(row.line.placement, **changes)  # type: ignore[type-var]
        out.append(dataclasses.replace(row.line, placement=placement))
    return out


def with_grid(
    rows: Sequence[GpsRow],
    grid: Grid,
    measured: tuple[Mapping[Path, float], Mapping[Path, bool]] | None = None,
) -> tuple[list[GpsRow], dict[Path, float]]:
    """Rows against an existing grid: a ready line with no trace inside it
    becomes refused `OUTSIDE`; the dict holds the metres outside for every
    ready row that stays. `measured` (metres outside, any trace inside; both by
    path) reuses what the caller already computed with `metres_outside`."""
    out: list[GpsRow] = []
    outside: dict[Path, float] = {}
    for row in rows:
        if row.line is None or row.refusal is not None:
            out.append(row)
            continue
        if measured is not None and row.path in measured[0]:
            metres, any_inside = measured[0][row.path], measured[1][row.path]
        else:
            metres, any_inside = metres_outside(grid, row.line.trace_coords({}))
        if not any_inside:
            out.append(dataclasses.replace(row, line=None, refusal=OUTSIDE.format(gid=grid.id)))
        else:
            out.append(row)
            outside[row.path] = metres
    return out, outside


def rtk_survey(rows: Sequence[GpsRow], grid_lines: Sequence[Line] = ()) -> bool:
    """Whether the import is an RTK survey (M17d): any row placed by RTK, a
    refused one included, or any GPS line already on the target grid
    (`grid_lines`) placed by RTK. A tape line says nothing either way."""
    if any(r.anchor_on == ANCHOR_RTK for r in rows):
        return True
    return any(
        isinstance(ln.placement, TrackPlacement) and ln.placement.anchor_on == ANCHOR_RTK
        for ln in grid_lines
    )


def place_by_defaults(rows: Sequence[GpsRow], grid_lines: Sequence[Line] = ()) -> dict[Path, str]:
    """Where each ready line without RTK starts: PLACE_GRID in an RTK survey
    (it is handed on, its neighbours placing it better than its own fixes),
    else PLACE_FIXES. Every other row has no choice and no entry."""
    choice = PLACE_GRID if rtk_survey(rows, grid_lines) else PLACE_FIXES
    return {r.path: choice for r in rows if r.refusal is None and r.anchor_on == ANCHOR_ALL}


def with_place_by(rows: Sequence[GpsRow], choices: Mapping[Path, str]) -> list[GpsRow]:
    """The rows with each choice applied: a ready line without RTK set to
    PLACE_GRID is refused LOST_RTK, with no line but its counts, bridges, ends
    and anchor kept, so the hand-on takes it. Every other row is returned as is."""
    out: list[GpsRow] = []
    for r in rows:
        if r.refusal is None and r.anchor_on == ANCHOR_ALL and choices.get(r.path) == PLACE_GRID:
            out.append(dataclasses.replace(r, line=None, refusal=LOST_RTK))
        else:
            out.append(r)
    return out


def handed_on(rows: Sequence[GpsRow], gid: str | None) -> list[Path]:
    """The files the hand-on gives the Grid page, in row order: every refused
    row but those already in the site, outside the grid `gid`, outside what the
    CRS can place (a position, decision 15), unreadable (no trace count, so a
    Grid row could never import it), or the lesser file of a MALÅ pair (its
    traces go in with the other file). LOST_RTK rows are among them."""
    outside = None if gid is None else OUTSIDE.format(gid=gid)
    crs_prefix = OUTSIDE_CRS.split("{", 1)[0]
    pair_prefix = SAME_TRACES.split("{", 1)[0]
    return [
        r.path
        for r in rows
        if r.refusal is not None
        and r.refusal != ALREADY_IN_SITE
        and r.refusal != outside
        and not r.refusal.startswith(crs_prefix)
        and not r.refusal.startswith(pair_prefix)
        and r.n_traces is not None
    ]


def import_messages(
    rows: Sequence[GpsRow],
    imported: int,
    *,
    into: str,
    gid: str,
    outside: Mapping[Path, float] = {},  # noqa: B006 -- read only
    handed_on: Collection[Path] = (),
) -> list[str]:
    """What the plugin says after an import: the count and where it went (none
    when nothing was imported), then
    every bridge, then every end run over END_LIMIT_M, then each line's metres
    outside its grid, then every refused file that is not handed on.
    `into` is "new grid G (w × l m, spacing s m)" or just the grid's id; `gid`
    is the grid's id, named in the outside warnings."""
    ready = [r for r in rows if r.refusal is None]
    # Nothing imported (a hand-on alone): no headline, only what was left out.
    out = [f"imported {imported} GPS line(s) into {into}"] if imported else []
    for r in ready:
        for b in r.bridges:
            out.append(
                f"{r.path.name}: {b.metres:.1f} m without an RTK fix, "
                f"traces {b.first_trace}–{b.last_trace}"
            )
    for r in ready:
        start, end = r.end_runs
        if start > END_LIMIT_M:
            out.append(f"{r.path.name}: its start runs {start:.1f} m before the first RTK fix")
        if end > END_LIMIT_M:
            out.append(f"{r.path.name}: its end runs {end:.1f} m past the last RTK fix")
    for r in ready:
        metres = outside.get(r.path, 0.0)
        if metres >= OUTSIDE_NOTE_M:
            out.append(
                f"{r.path.name}: {metres:.1f} m lies outside {gid} and is left out of its slices"
            )
    for r in rows:
        if r.refusal is not None and r.path not in handed_on:
            out.append(f"not imported: {r.path.name} ({r.refusal})")
    return out


def count_with_gps(paths: Sequence[Path]) -> int:
    """How many of the files in `paths` have a GPS log with at least two fixes
    with a position (the Add data dialog's GPS note): DZT, MALÅ or SEG-Y."""

    def placeable(path: Path) -> bool:
        log = _log_for(Path(path))
        if log is None:
            return False
        return sum(1 for f in log.fixes if math.isfinite(f.lat) and math.isfinite(f.lon)) >= 2

    return sum(1 for p in paths if placeable(p))


@dataclass(frozen=True)
class TapeGuess:
    """A leftover file's offset and direction on one grid axis, guessed from the
    GPS lines either side of it in file order, and the note that says how."""

    axis: str
    offset: float
    direction: int
    note: str


def _placed_line(coords: np.ndarray, grid: Grid) -> GridRun:
    return grid_run(grid.to_local(np.asarray(coords, dtype=float)))


def _spacings(k: int) -> str:
    return f"{k} spacing" if k == 1 else f"{k} spacings"


def guess_tape_rows(
    order: Sequence[Path], placed: Mapping[Path, np.ndarray], grid: Grid
) -> dict[Path, TapeGuess]:
    """A tape guess for each path in `order` that is not in `placed`.

    The offset is interpolated by file position between the nearest placed
    lines before and after; at an end, one `grid.default_spacing` per file
    further on, away from the placed line before it (or `+` with only one
    placed line; mirrored at the start). The direction is opposite the line
    before it in file order, placed or guessed, or opposite the line after it
    for the first file. A file is left out unless every neighbour used runs
    within ALONG_DEG of the same grid axis."""
    paths = list(order)
    info = {i: _placed_line(placed[p], grid) for i, p in enumerate(paths) if p in placed}
    idx = sorted(info)
    if not idx:
        return {}
    spacing = grid.default_spacing
    # offsets and the neighbours each leftover leans on
    guesses: dict[int, tuple[str, float, str]] = {}
    for i in range(len(paths)):
        if i in info:
            continue
        before = [j for j in idx if j < i]
        after = [j for j in idx if j > i]
        if before and after:
            a, b = before[-1], after[0]
            used = [info[a], info[b]]
            t = (i - a) / (b - a)
            offset = info[a].offset + (info[b].offset - info[a].offset) * t
            note = f"between {paths[a].stem} and {paths[b].stem}"
        elif before:
            a = before[-1]
            used = [info[a]]
            sign = 1.0
            if len(before) > 1:
                used.append(info[before[-2]])
                d = info[a].offset - info[before[-2]].offset
                sign = -1.0 if d < 0 else 1.0
            offset = info[a].offset + sign * spacing * (i - a)
            note = f"{_spacings(i - a)} after {paths[a].stem}"
        else:
            b = after[0]
            used = [info[b]]
            sign = -1.0
            if len(after) > 1:
                used.append(info[after[1]])
                d = info[after[1]].offset - info[b].offset
                sign = 1.0 if d < 0 else -1.0
            offset = info[b].offset + sign * spacing * (b - i)
            note = f"{_spacings(b - i)} before {paths[b].stem}"
        axes = {u.axis for u in used}
        if len(axes) != 1 or None in axes:
            continue
        guesses[i] = (axes.pop() or "y", offset, note)
    # directions: zigzag from the placed lines, forwards then backwards
    direction: dict[int, int] = {i: v.direction for i, v in info.items()}
    for i in range(len(paths)):
        if i in direction:
            continue
        if i - 1 in direction and i > idx[0]:
            direction[i] = -direction[i - 1]
    for i in range(idx[0] - 1, -1, -1):
        direction[i] = -direction[i + 1]
    out: dict[Path, TapeGuess] = {}
    for i, (axis, offset, note) in guesses.items():
        out[paths[i]] = TapeGuess(axis, offset, direction[i], note)
    return out


def neighbours(
    order: Sequence[Path],
    placed: Mapping[Path, np.ndarray],
    grid_lines: Sequence[Line],
    grid: Grid,
) -> tuple[list[Path], dict[Path, np.ndarray]]:
    """`order` and `placed` with the lines already on `grid` added, for
    `guess_tape_rows` (M17d): a replacement line is guessed between the grid's
    lines as well as this import's. A GPS line placed without RTK stays out,
    its scatter being no guide; a tape line joins. Files are matched by
    `Path.resolve()`: a grid line gives way to the import's own placed line,
    and lends its coordinates to the import's entry for a file the import did
    not place (one selected again, already in the site). The order is file
    order (`lookup.sort_files`) over them all."""
    in_order = {Path(p).resolve(): Path(p) for p in order}
    seen = {Path(p).resolve() for p in placed}
    joined: dict[Path, np.ndarray] = dict(placed)
    extra: list[Path] = []
    for ln in grid_lines:
        pl = ln.placement
        if isinstance(pl, TrackPlacement) and pl.anchor_on != ANCHOR_RTK:
            continue
        path = Path(ln.path)
        key = path.resolve()
        if key in seen:
            continue
        seen.add(key)
        coords = ln.trace_coords({grid.id: grid})
        if key in in_order:
            joined[in_order[key]] = coords
        else:
            joined[path] = coords
            extra.append(path)
    return sort_files([*order, *extra]), joined


def guess_hand_on(
    order: Sequence[Path],
    placed: Mapping[Path, np.ndarray],
    grid_lines: Sequence[Line],
    grid: Grid,
) -> dict[Path, TapeGuess]:
    """The hand-on's guesses (M17d): from this import's own lines first, as
    before M17d, and from the grid's lines too (`neighbours`) only for a file
    that gets no guess that way, such as a replacement line added on its own.
    Merging by file number alone would let another day's numbering (restarted,
    or in a higher run) cut into guesses the import's own lines make well."""
    guesses = guess_tape_rows(order, placed, grid)
    left = [p for p in order if p not in placed and p not in guesses]
    if left and grid_lines:
        more = guess_tape_rows(*neighbours(order, placed, grid_lines, grid), grid)
        guesses.update({p: more[p] for p in left if p in more})
    return guesses
