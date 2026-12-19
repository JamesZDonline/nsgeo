"""Picks the Profile panel asks to add, delete or undo, put into the session.

Holds `ProfilePicks`, which `NsgeoPlugin.initGui` builds once the Profile
panel and the cut sections exist, and connects the Profile panel's
`pick_requested`, `pick_delete_requested` and `pick_undo_requested` to. A
pick on a line goes to the session at the time the profile shows; a pick
on a cut takes its distance and provenance from the section on screen
(cut_sections.py, `CutSections`); a delete or an undo says on the message
bar what it did. Whatever stops a pick landing goes on the message bar
too. The requests come from ui/profile_dock.py (`_pick`,
`_on_pick_delete_requested`, `_on_undo_key`), and the session's side is
session_parts/picks.py's `add_pick`, `add_cut_pick`, `delete_pick` and
`undo_pick`.

Its slots guard their bodies, as plugin.py's module docstring explains;
"the module docstring" in the comments below means that one.
"""

from __future__ import annotations

from nsgeo.model import is_cut_key
from qgis.core import Qgis

from nsgeo_qgis.cut_sections import CutSections
from nsgeo_qgis.plugin_parts import Reporter
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.profile_dock import ProfileDock


class ProfilePicks:
    """Puts the picks the Profile panel asks for into the session, and says why one did not land."""

    def __init__(
        self,
        session: SiteSession,
        profile_dock: ProfileDock,
        cut_sections: CutSections,
        reporter: Reporter,
    ) -> None:
        self.session: SiteSession | None = session
        self.profile_dock: ProfileDock | None = profile_dock
        self.cut_sections: CutSections | None = cut_sections
        self._reporter = reporter

    def dispose(self) -> None:
        """Drop the panel, the cut sections and the session, where `unload` drops the
        Profile panel."""
        self.profile_dock = None
        self.cut_sections = None
        self.session = None

    def on_pick_requested(self, key: str, trace: int, time_ns: float) -> None:
        """Relay a pick from the profile to the session.

        `session.picks.add_pick` is NEVER connected to a signal directly. It
        raises by design -- on a non-working line, on a non-finite time,
        on a failed provider write -- and an exception escaping a slot
        prints and passes on this build but reaches `qFatal()` in the
        `qgis/qgis:ltr` container and aborts the whole job. It also has
        somewhere better to go: a pick is authored data with no other
        source of truth, so the reason it did not land belongs on the
        message bar, not in a log the user is not reading.
        """
        try:
            if self.session is None:
                return
            if is_cut_key(key):
                self._add_cut_pick(key, trace, time_ns)
            else:
                dock = self.profile_dock
                shown = 0.0 if dock is None else dock.shown_zero_ns()
                self.session.picks.add_pick(key, trace, time_ns, zero_ns=shown)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not author the pick: {exc}", Qgis.MessageLevel.Critical)

    def on_pick_delete_requested(self, key: str, fid: int) -> None:
        """Relay a pick to delete from the profile to the session (#36), and say what
        happened on the message bar: what went and how to get it back, or why not.
        Guarded for the reason `on_pick_requested` gives."""
        try:
            if self.session is None:
                return
            text = self.session.picks.delete_pick(key, fid)
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not delete the pick: {exc}", Qgis.MessageLevel.Warning)
            return
        self._reporter.message(text, Qgis.MessageLevel.Info)

    def on_pick_undo_requested(self) -> None:
        """Ctrl+Z on the profile: undo the newest pick action and say what it did (#36)."""
        try:
            if self.session is None:
                return
            text = self.session.picks.undo_pick()
        except Exception as exc:  # noqa: BLE001 -- see the module docstring
            self._reporter.message(f"could not undo: {exc}", Qgis.MessageLevel.Warning)
            return
        self._reporter.message(text, Qgis.MessageLevel.Info)

    def _add_cut_pick(self, key: str, column: int, time_ns: float) -> None:
        """A pick on the open cut: its distance and provenance come from the
        section on screen (cut spec §4.5). No section means no column to
        click, so the reason it has none goes on the message bar."""
        assert self.session is not None
        section = None if self.profile_dock is None else self.profile_dock.shown_cut_section(key)
        if section is None:
            raise RuntimeError("the profile shows no section for this cut, so there is no column")
        distances = section.columns.distance_m
        index = max(0, min(int(column), distances.size - 1))
        sections = self.cut_sections
        provenance = (
            section.provenance_json
            if sections is None
            else sections.pick_provenance(section, time_ns)
        )
        self.session.picks.add_cut_pick(key, index, float(distances[index]), time_ns, provenance)
