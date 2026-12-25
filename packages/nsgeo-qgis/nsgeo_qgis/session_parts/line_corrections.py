"""Corrections to one line's own record: trims and kept rows, GPS carry rows, destagger.

Holds `LineCorrections`, which `SiteSession.__init__` builds and keeps as
`session.line_corrections`. Each method changes one thing in a line's own
`Line` record and puts the new record where the old one stood, under the
same key, so the line's stack, profile and picks stay attached: its trim
rows (`trim`, `undo_trim`, `move_trim`), its kept rows, where the operator
kept traces nsgeo suggested trimming (`keep`, `undo_keep`), a GPS carry row
rejected or marked real (`set_not_a_carry`, `set_real_carry`), and the
destagger of GPS lines (`set_travel_shift`). A change marks the survey
unsaved and is announced on the session's `trims_changed`,
`carries_changed` or `lines_changed`. Every change but a real carry also
re-attaches the line's source, if its stack has one, before that signal,
and `stack_changed` follows it. The Profile panel's Trim mode asks for the
trims and carry rows: open ui/profile_dock.py next. Survey's Set
destagger… is in plugin_parts/line_edits_flow.py.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from nsgeo.geometry import TrackPlacement
from nsgeo.model import Line, Site, Trim, add_trim_pieces, move_trim, remove_trim

if TYPE_CHECKING:
    from nsgeo_qgis.session import SiteSession


class LineCorrections:
    """Corrections to one line's own record: trims, kept rows, carry rows, destagger.

    One per session, held as `session.line_corrections`; see the module docstring.
    """

    def __init__(
        self,
        session: SiteSession,
        *,
        require_site: Callable[[], Site],
        mark_dirty: Callable[[], None],
        replace_line: Callable[[str, Line], None],
        reattach_gps_sources: Callable[[Iterable[str]], list[str]],
    ) -> None:
        self._session = session
        self._require_site = require_site
        self._mark_dirty = mark_dirty
        self._replace_line = replace_line
        self._reattach_gps_sources = reattach_gps_sources

    def set_travel_shift(self, keys: Iterable[str], metres: float) -> None:
        """Set the destagger of every GPS line in `keys` to `metres`, as one change:
        one dirty mark and one `lines_changed`, and nothing at all when no line
        would change.

        All or nothing: every key is checked first, so an unknown key raises
        `KeyError`, a tape line `ValueError("{name} is not a GPS line")`, and a
        non-finite `metres` `ValueError`, each with the site untouched. A line
        keeps its key, so its stack, profile and picks stay attached.
        """
        self._require_site()
        unique = list(dict.fromkeys(keys))
        lines = [self._session.line_for_key(key) for key in unique]
        for line in lines:
            if not isinstance(line.placement, TrackPlacement):
                raise ValueError(f"{line.path.stem} is not a GPS line")
        if not math.isfinite(metres):
            raise ValueError(f"travel_shift must be finite, got {metres!r}")
        changing = [
            (key, line)
            for key, line in zip(unique, lines)
            if line.placement.travel_shift != metres  # type: ignore[union-attr]
        ]
        if not changing:
            return
        for key, line in changing:
            placement = dataclasses.replace(line.placement, travel_shift=metres)  # type: ignore[type-var]
            self._replace_line(key, dataclasses.replace(line, placement=placement))
        self._mark_dirty()
        # Before the signal, so a view told the line moved never draws the old
        # record under the new axis; `stack_changed` follows the signal.
        reattached = self._reattach_gps_sources([key for key, _ in changing])
        notice = self._session.elevation.follow(line.placement.grid_id for _, line in changing)
        self._session.lines_changed.emit()
        if notice:
            self._session.elevation_notice.emit(notice)
        for key in reattached:
            self._session.stack_changed.emit(key)

    def _carry_row_windows(self, line: Line, first: int, last: int) -> tuple[tuple[int, int], ...]:
        """The anchor windows of the carry row `(first, last)` of `line`. A tape line raises
        `ValueError("{stem} is not a GPS line")`, a range that is no row
        `ValueError("traces {first}\u2013{last} are not a carry of {stem}")`."""
        if not isinstance(line.placement, TrackPlacement):
            raise ValueError(f"{line.path.stem} is not a GPS line")
        for c in line.carries():
            if (c.first, c.last) == (first, last):
                return tuple(c.windows)
        raise ValueError(f"traces {first}\u2013{last} are not a carry of {line.path.stem}")

    def set_not_a_carry(self, key: str, first: int, last: int, rejected: bool) -> None:
        """Reject (`rejected`) or restore the carry row `first..last` of a GPS line (a row's
        range, `Line.carries()`): every window of the row is added to, or removed from, the
        placement's `not_carries`, so the row's traces are placed evenly between its fixes by
        the GPS and no step in it is a gap. One change, as `set_travel_shift`; then
        `carries_changed(key)`.

        Everything is checked first: an unknown key raises `KeyError`, a tape line
        `ValueError("{stem} is not a GPS line")`, and rejecting a range that is no row of
        the line a `ValueError`, each with the site untouched. Restoring a range with
        nothing saved changes nothing and emits nothing.
        """
        self._require_site()
        line = self._session.line_for_key(key)
        placement = line.placement
        if not isinstance(placement, TrackPlacement):
            raise ValueError(f"{line.path.stem} is not a GPS line")
        first, last = int(first), int(last)
        saved = placement.not_carries
        if rejected:
            windows = self._carry_row_windows(line, first, last)
            wanted = (*saved, *(w for w in windows if w not in saved))
        else:
            # A restored range with no row any more still clears what its pair saved.
            rows = [c for c in line.carries() if (c.first, c.last) == (first, last)]
            windows = tuple(rows[0].windows) if rows else ((first, last),)
            wanted = tuple(p for p in saved if p not in windows)
        if wanted == saved:
            return
        self._replace_line(
            key,
            dataclasses.replace(line, placement=dataclasses.replace(placement, not_carries=wanted)),
        )
        self._mark_dirty()
        # Before the signal, as `set_travel_shift`: the picks follow the new placement.
        reattached = self._reattach_gps_sources([key])
        notice = self._session.elevation.follow([placement.grid_id])
        self._session.lines_changed.emit()
        if notice:
            self._session.elevation_notice.emit(notice)
        for attached in reattached:
            self._session.stack_changed.emit(attached)
        self._session.carries_changed.emit(key)

    def set_real_carry(self, key: str, first: int, last: int, real: bool) -> None:
        """Mark (`real`) or unmark the carry row `first..last` as a real carry: its windows
        go in, or out of, `Line.real_carries` (plain ints, sorted, no repeats). Nothing is
        placed or drawn differently, so only `carries_changed(key)` follows, and only when
        something changed.

        The refusals are `set_not_a_carry`'s: a tape line, and marking a range that is no
        row of the line.
        """
        self._require_site()
        line = self._session.line_for_key(key)
        first, last = int(first), int(last)
        saved = tuple((int(a), int(b)) for a, b in line.real_carries)
        if real:
            windows = self._carry_row_windows(line, first, last)
            wanted = {*saved, *((int(a), int(b)) for a, b in windows)}
        else:
            if not isinstance(line.placement, TrackPlacement):
                raise ValueError(f"{line.path.stem} is not a GPS line")
            rows = [c for c in line.carries() if (c.first, c.last) == (first, last)]
            gone = {(int(a), int(b)) for a, b in rows[0].windows} if rows else {(first, last)}
            wanted = set(saved) - gone
        result = tuple(sorted(wanted))
        if result == saved:
            return
        self._replace_line(key, dataclasses.replace(line, real_carries=result))
        self._mark_dirty()
        self._session.carries_changed.emit(key)

    def trim(self, key: str, trim: Trim) -> None:
        """Trim traces `trim.first..trim.last` of the line. Overlap with an
        existing trim is clipped off the new row, and every part left is its own
        row (`add_trim_pieces`): a suggestion over a smaller trim is trimmed on
        both sides."""
        self._edit_trims(
            key, lambda line: dataclasses.replace(line, trims=add_trim_pieces(line.trims, trim))
        )

    def keep(self, key: str, row: Trim) -> None:
        """Record that the operator kept `row`'s traces against a suggestion. The
        trims are not touched."""
        self._edit_trims(key, lambda line: dataclasses.replace(line, kept=(*line.kept, row)))

    def undo_trim(self, key: str, index: int) -> None:
        """Remove the line's trim row number `index` (`IndexError` if none)."""

        def edit(line: Line) -> Line:
            if not 0 <= index < len(line.trims):
                raise IndexError(f"no trim row {index}")
            return dataclasses.replace(line, trims=remove_trim(line.trims, index))

        self._edit_trims(key, edit)

    def undo_keep(self, key: str, index: int) -> None:
        """Remove the line's kept row number `index` (`IndexError` if none)."""

        def edit(line: Line) -> Line:
            if not 0 <= index < len(line.kept):
                raise IndexError(f"no kept row {index}")
            return dataclasses.replace(line, kept=line.kept[:index] + line.kept[index + 1 :])

        self._edit_trims(key, edit)

    def move_trim(self, key: str, index: int, first: int, last: int) -> None:
        """Move the line's trim row `index` to `first..last`, clamped to its neighbours."""
        self._edit_trims(
            key,
            lambda line: dataclasses.replace(line, trims=move_trim(line.trims, index, first, last)),
        )

    def _edit_trims(self, key: str, edit: Callable[[Line], Line]) -> None:
        self._require_site()
        line = self._session.line_for_key(key)
        new = edit(line)
        # `Line` compares by identity, so the trim and kept rows are what say "no change".
        if (new.trims, new.kept) == (line.trims, line.kept):
            return
        self._replace_line(key, new)
        self._mark_dirty()
        # Before the signal, as `set_travel_shift`: a view told the trims changed
        # never draws the old record.
        reattached = self._reattach_gps_sources([key])
        self._session.trims_changed.emit(key)
        for k in reattached:
            self._session.stack_changed.emit(k)
