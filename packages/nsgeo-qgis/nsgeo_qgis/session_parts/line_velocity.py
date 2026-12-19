"""A line's velocity and where it came from, its stored hyperbola fits, its antenna separation.

Holds `LineVelocity`, which `SiteSession.__init__` builds and keeps as
`session.line_velocity`. Each change puts a new `Line` record where the old
one stood, under the same key, marks the survey unsaved and is announced on
the session's `lines_changed`: a line's velocity with the record of where it
came from (`apply_line_velocity`), one velocity for many lines
(`set_lines_velocity`), a hyperbola fit stored or deleted
(`add_velocity_fit`, `remove_velocity_fit`) and the antenna separation its
fits are measured with (`set_antenna_sep`). `member_state` and `member_fit`
say where a velocity record's fit stands now. Which velocity a line or a cut
then uses stays on the session (`resolved_velocity`). The velocity dialog
lists the fits and their records: open ui/velocity_dialog.py next. The
Profile panel stores a fit and applies its velocity (ui/profile_dock.py).
The Survey panel's Set velocity… items are answered in
plugin_parts/velocity_flow.py, and its Clear velocity override in
ui/survey_dock.py.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from nsgeo.model import Line, Site
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_fit import MAX_ANTSEP_M, StoredFit, fit_number
from nsgeo.velocity_source import SourceFit, VelocitySource

if TYPE_CHECKING:
    from nsgeo_qgis.session import SiteSession


class LineVelocity:
    """A line's velocity, its stored fits and its antenna separation.

    One per session, held as `session.line_velocity`; see the module docstring.
    """

    def __init__(
        self,
        session: SiteSession,
        *,
        require_site: Callable[[], Site],
        mark_dirty: Callable[[], None],
        replace_line: Callable[[str, Line], None],
        find_line: Callable[[str], Line | None],
    ) -> None:
        self._session = session
        self._require_site = require_site
        self._mark_dirty = mark_dirty
        self._replace_line = replace_line
        self._find_line = find_line

    def set_lines_velocity(self, keys: Iterable[str], model: VelocityModel | None) -> list[str]:
        """Set (or, with None, clear) the velocity override of every line in
        `keys` and drop each one's velocity source record, as one change: one
        dirty mark and one `lines_changed`, and nothing at all when no line
        would change. Saved fits stay on the lines (#58).

        A line already holding exactly `model` with no record is left alone.
        All or nothing: an unknown key raises `KeyError` with the site untouched.
        Returns the keys that changed.
        """
        self._require_site()
        unique = list(dict.fromkeys(keys))
        lines = [self._session.line_for_key(key) for key in unique]
        changing = [
            (key, line)
            for key, line in zip(unique, lines)
            if line.velocity != model or line.velocity_source is not None
        ]
        if not changing:
            return []
        for key, line in changing:
            # A bare number has no source: the record goes (grid velocity spec §7.2).
            self._replace_line(key, dataclasses.replace(line, velocity=model, velocity_source=None))
        self._mark_dirty()
        self._session.lines_changed.emit()
        return [key for key, _ in changing]

    def apply_line_velocity(
        self, key: str, model: VelocityModel | None, source: VelocitySource | None
    ) -> None:
        """Set a line's velocity and the record of where it came from, in one
        `lines_changed`. Nothing changes, signals or marks the survey dirty when
        the line already holds both (an untouched Apply, spec 7.2 rule 1).
        A bare number, typed or cleared, has no record: `source` None."""
        self._require_site()
        line = self._session.line_for_key(key)
        if line.velocity == model and line.velocity_source == source:
            return
        new_line = dataclasses.replace(line, velocity=model, velocity_source=source)
        self._replace_line(key, new_line)
        self._mark_dirty()
        self._session.lines_changed.emit()

    def add_velocity_fit(self, key: str, fit: StoredFit) -> str:
        """Store a hyperbola fit on the line under a fresh id and return it.
        Stores only: no velocity changes (`apply_line_velocity` does that)."""
        self._require_site()
        line = self._session.line_for_key(key)
        highest = max((fit_number(i) for i in line.velocity_fits), default=0)
        n = max(line.fit_serial, highest) + 1
        fit_id = f"fit-{n}"
        new_line = dataclasses.replace(
            line, velocity_fits={**line.velocity_fits, fit_id: fit}, fit_serial=n
        )
        self._replace_line(key, new_line)
        self._mark_dirty()
        self._session.lines_changed.emit()
        return fit_id

    def set_antenna_sep(self, keys: Iterable[str], value: float | None) -> None:
        """Set the antenna separation of the lines under `keys` to `value`
        metres, or unset it with None (#296), as one change: one dirty mark and
        one `lines_changed`, and none when no line changes. Their fits are then
        measured with it wherever they are shown; no velocity changes. Raises
        `ValueError` for a value outside 0 to `MAX_ANTSEP_M` and `KeyError` for a
        key that names no line, before changing anything."""
        if value is not None and not (math.isfinite(value) and 0.0 <= value <= MAX_ANTSEP_M):
            raise ValueError(
                f"The antenna separation must be from 0 to {MAX_ANTSEP_M:g} m; got {value}."
            )
        lines = {key: self._session.line_for_key(key) for key in keys}
        changed = False
        for key, line in lines.items():
            if line.antenna_sep_m == value:
                continue
            self._replace_line(key, dataclasses.replace(line, antenna_sep_m=value))
            changed = True
        if changed:
            self._mark_dirty()
            self._session.lines_changed.emit()

    def remove_velocity_fit(self, key: str, fit_id: str) -> None:
        """Delete a stored fit. A velocity it set stays, and so does the record
        of it: the record copies the fit's numbers, so it stays reproducible
        and shows the member as deleted (grid velocity spec §7.3)."""
        self._require_site()
        line = self._session.line_for_key(key)
        if fit_id not in line.velocity_fits:
            raise KeyError(f"line {key!r} has no stored fit {fit_id!r}")
        fits = {i: f for i, f in line.velocity_fits.items() if i != fit_id}
        new_line = dataclasses.replace(line, velocity_fits=fits)
        self._replace_line(key, new_line)
        self._mark_dirty()
        self._session.lines_changed.emit()

    def member_state(self, member: SourceFit, grid_id: str | None = None) -> str:
        """Where a record's member stands now: `"present"`, `"deleted"`,
        `"line removed"`, `f"line moved to grid {gid}"` (only when `grid_id` is
        given and the line is on another grid) or `"line moved off this grid"`
        (the line is no longer on any grid)."""
        self._require_site()
        line = self._find_line(member.line_key)
        if line is None:
            return "line removed"
        if not any(member.names(i, f) for i, f in line.velocity_fits.items()):
            return "deleted"
        if grid_id is not None:
            now = getattr(line.placement, "grid_id", None)
            if now is None:
                return "line moved off this grid"
            if now != grid_id:
                return f"line moved to grid {now}"
        return "present"

    def member_fit(self, member: SourceFit) -> StoredFit | None:
        """The stored fit `member` copied, or None unless it is still `"present"`."""
        self._require_site()
        line = self._find_line(member.line_key)
        if line is None:
            return None
        fit = line.velocity_fits.get(member.fit_id)
        return fit if fit is not None and member.names(member.fit_id, fit) else None
