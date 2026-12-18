"""The picks made by hand on a profile, and the profile's pick undo history.

Holds `Pick`, one authored pick, and `Picks`, which `SiteSession.__init__`
builds and keeps as `session.picks`. `Picks` adds a pick on the working line
(`add_pick`) or the working cut (`add_cut_pick`), deletes one and undoes the
newest of those (`delete_pick`, `undo_pick`), and reads a line's picks back
(`picks_for`, `picks_with_ids`); each change is announced on the session's
`picks_changed`. It writes nothing itself: layers.py's `SiteLayers` registers
itself as the pick store (`set_pick_store`) and holds the picks layer in the
site's GeoPackage. The requests come from plugin_parts/profile_picks.py; open
layers.py next to see how a pick is stored, and followed when its line moves.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import math
from typing import TYPE_CHECKING, Any

from nsgeo.model import Line, is_cut_key
from nsgeo.processing import retime_ns

if TYPE_CHECKING:
    from nsgeo_qgis.session import SiteSession


@dataclasses.dataclass(frozen=True)
class Pick:
    """One authored pick: a trace and a two-way time on one line.

    Time is the truth. `distance_m`, `depth_m` and `velocity_m_ns` are
    conveniences that can be recomputed from the line's geometry and its
    resolved velocity model, and are `None` when the line cannot supply
    them (a time-triggered acquisition has no distance axis).

    `feature_id` and `seq` are written null by M8 and exist now so that a
    horizon later is an ordered run of existing picks sharing a
    `feature_id`, needing no migration of an authored table (spec §4.2).
    `picks` is the one table `survey.nsgeo.json` cannot regenerate, and
    this project has already had to repair its storage twice; the cheap
    time to add these columns is before there are horizons to migrate.
    """

    line_key: str
    trace: int
    time_ns: float
    distance_m: float | None
    depth_m: float | None
    velocity_m_ns: float | None
    stack_json: str
    note: str
    created: str
    feature_id: str | None = None
    seq: int | None = None
    # #97: `time_ns` is measured from this radar-clock time. None means the
    # radar clock itself (a row written before the column existed).
    zero_ns: float | None = None

    @property
    def radar_ns(self) -> float:
        """The pick's time on the radar clock, the one that never moves."""
        return retime_ns(self.time_ns, self.zero_ns or 0.0, 0.0)


@dataclasses.dataclass(frozen=True)
class _PickAction:
    """One entry of the profile's pick undo history (#36): a pick made (`added`, its row
    `fid`, as written) or deleted (`deleted`, with the snapshot `take_pick` returned)."""

    kind: str  # "added" | "deleted"
    fid: int
    pick: Pick
    snapshot: Any = None


#: What Ctrl+Z on the profile says when the history is empty (#36).
NOTHING_TO_UNDO = (
    "Nothing to undo: no pick has been made or deleted in the profile since the site was opened."
)


class Picks:
    """The open site's picks: made, deleted and undone from the profile, and read back.

    One per session, held as `session.picks`; see the module docstring.
    """

    def __init__(self, session: SiteSession) -> None:
        self._session = session
        # Set by SiteLayers' own constructor (see set_pick_store). None
        # until then, which is the normal state of a session built by a
        # test that has no layers at all.
        self._pick_store: Any | None = None
        # The pick actions made from the profile this site session, oldest first, for
        # `undo_pick` (#36). Cleared by `close_site`.
        self._pick_history: list[_PickAction] = []

    def clear_history(self) -> None:
        """Forget every pick action `undo_pick` could undo. `SiteSession.close_site`
        calls it."""
        self._pick_history = []

    # ---- picks (spec §4) --------------------------------------------------
    @property
    def pick_store(self) -> Any | None:
        # The read half of set_pick_store. Observed by tests, no production
        # caller: the write path reaches the store through _pick_store
        # directly. Kept anyway -- it is the symmetric public counterpart
        # to a public setter, and it is what lets the registration test
        # assert without reaching into the private attribute.
        return self._pick_store

    def set_pick_store(self, store: Any) -> None:
        """Register the object that actually writes picks.

        Spec §4.1 names `session.add_pick`, and the invariant it enforces
        (a pick targets the WORKING line) belongs here beside
        `set_trace`'s and `set_selection`'s identical guards. The *write*
        cannot be here: this object holds no `QgsVectorLayer`, and the
        parent spec §4.3 rule 2 forbids opening a second OGR handle on a
        GeoPackage QGIS already has open. `SiteLayers` holds the loaded
        layer and registers itself from its own constructor.

        This makes the reference cycle session <-> layers explicit.
        Deliberate: neither class defines `__del__`, so Python's cycle
        collector handles it, and `plugin.unload()` drops both together.
        """
        self._pick_store = store

    def add_pick(self, key: str, trace: int, time_ns: float, *, zero_ns: float = 0.0) -> Pick:
        """Author one pick on the WORKING line.

        `time_ns` is measured from `zero_ns` (the zero of the view it was
        clicked on), so its radar time is `time_ns + zero_ns`. That radar time
        is clamped into the header window, then stored measured from the
        line's own zero (`line_zero`), with that zero; when the line's zero is
        unknown it is stored on the radar clock with no zero (#97).

        `key` must be `current_key`. This is the same guard `set_trace`
        and `set_selection` carry, and it exists here rather than only in
        the dock for the reason spec §3.3 gives: `current_key` is what
        every destructive operation resolves through, and a preview must
        never reach one. M7's reviews found three separate attempts by a
        preview to reach a write; the structural answer is to refuse in
        the session, where no caller can forget.

        Unlike `set_trace`, this RAISES rather than returning silently. A
        trace that does not move is invisible and harmless; a pick that
        does not appear is authored data lost with no message. The caller
        is `plugin.py`'s relay, which puts the reason on the message bar.

        `picks_changed` is emitted only after the store's write returns:
        announcing a pick that is not on disk is the worst report
        available for the one table `survey.nsgeo.json` cannot
        regenerate.

        Does NOT dirty the session. A pick goes straight into the
        GeoPackage; `survey.nsgeo.json` is untouched, so `Save site`
        would have nothing to write and prompting for it would be a lie.
        """
        if key != self._session.current_key:
            raise ValueError(
                f"a pick targets the working line ({self._session.current_key!r}), not {key!r}; "
                f"select the line on the map to work on it"
            )
        if self._pick_store is None:
            raise RuntimeError("no pick store is attached to this session; cannot author a pick")
        if not math.isfinite(time_ns):
            raise ValueError(f"a pick needs a finite two-way time, not {time_ns!r}")
        if not math.isfinite(zero_ns):
            raise ValueError(f"a pick needs a finite time zero, not {zero_ns!r}")
        line = self._session.line_for_key(key)
        index = max(0, min(int(trace), line.n_traces - 1))
        if index in line.trimmed_traces():
            raise ValueError(f"trace {index} is trimmed; a pick cannot go on it")
        # The view emits a pick for any left click in the widget, and
        # ViewTransform.time_of_y does not clamp -- a click in the top
        # margin yields a time before the record starts. Clamped into the
        # line's own recorded window, the same way the trace is.
        #
        # Final review, Minor 8: `t_end` here is `t0 + (n_samples - 1) *
        # dt_ns` -- the time of the LAST sample -- while
        # `ViewTransform.t_end` is `t0 + n_samples * dt_ns`, one whole
        # sample interval later. That is deliberate, not a mismatch to
        # reconcile: a pick names a sample, and `n_samples - 1` is the
        # last one that actually exists, so this errs inward rather than
        # clamping to a time no sample was ever recorded at. Do not
        # "fix" the two to match.
        t0 = float(line.header.position_ns)
        t_end = t0 + (line.header.n_samples - 1) * float(line.header.dt_ns)
        lo, hi = (t0, t_end) if t0 <= t_end else (t_end, t0)
        radar = max(lo, min(retime_ns(float(time_ns), float(zero_ns), 0.0), hi))
        zero = self._session.line_zero(key)
        time = radar if zero is None else retime_ns(radar, 0.0, zero)
        distance_m, depth_m, velocity_m_ns = self.derived_pick_fields(key, index, time)
        pick = Pick(
            line_key=key,
            trace=index,
            time_ns=time,
            zero_ns=zero,
            distance_m=distance_m,
            depth_m=depth_m,
            velocity_m_ns=velocity_m_ns,
            # insert=False: reading the stack to record it must not be
            # what creates one. M7's Finding 4 is the same shape -- a
            # hovered line persisted an empty StepStack purely because
            # something asked for it.
            stack_json=json.dumps(self._session.stack_for(key, insert=False).to_dicts()),
            note="",
            created=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        )
        self._pick_history.append(_PickAction("added", self._pick_store.write_pick(pick), pick))
        self._session.picks_changed.emit()
        return pick

    def derived_pick_fields(
        self, key: str, trace: int, time_ns: float
    ) -> tuple[float | None, float, float]:
        """`(distance_m, depth_m, velocity_m_ns)` for a pick at `trace` and
        `time_ns` on line `key`, from the line's current placement and
        resolved velocity. `add_pick` records these, and `SiteLayers.
        follow_lines` re-derives them whenever a line or grid changes, so
        both read them from one place (line editing spec §4.4).

        `KeyError` for an unknown key. No clamping: `add_pick` clamps the
        trace and time before calling, and a stored pick is followed with
        the values it already holds.
        """
        line = self._session.line_for_key(key)
        model = self._session.resolved_velocity(key)
        # A plain list, not a numpy array: `depth_at`/`velocity_at` both
        # call `np.asarray` on whatever they are handed, so this keeps
        # numpy out of session.py's imports entirely for one scalar.
        times = [time_ns]
        return (
            self._pick_distance(line, trace),
            float(model.depth_at(times)[0]),
            float(model.velocity_at(times)[0]),
        )

    def add_cut_pick(
        self, key: str, column: int, distance_m: float, time_ns: float, stack_json: str
    ) -> Pick:
        """Author one pick on the WORKING cut (cut spec §4.5, calls 2 and 12).

        A cut pick is a distance along the cut and a time. `column` is the
        section column it was made on, stored in `trace` for the record
        only: a column's index changes with the cell size, so nothing ever
        places the pick by it. The distance is clamped into the cut. The
        time is on the cube's clock (call 18) and is stored as given,
        never converted, and never clamped to a line's window since a cut
        has none. `stack_json` is the section's provenance, in place of a
        line's stack.

        Refuses like `add_pick`: only the working key, and a raise rather
        than a silent no-op, since a pick that does not appear is authored
        data lost. Does not dirty the session, for the reason `add_pick`
        gives.
        """
        if not is_cut_key(key) or key != self._session.current_key:
            raise ValueError(
                f"a cut pick targets the working cut ({self._session.current_key!r}), not {key!r}; "
                f"select the cut to work on it"
            )
        if self._pick_store is None:
            raise RuntimeError("no pick store is attached to this session; cannot author a pick")
        if not math.isfinite(time_ns) or not math.isfinite(distance_m):
            raise ValueError(
                f"a pick needs a finite distance and time, not {distance_m!r} and {time_ns!r}"
            )
        cut = self._session.cut_for_key(key)
        distance = max(0.0, min(float(distance_m), cut.length_m))
        depth_m, velocity_m_ns = self.derived_cut_pick_fields(key, distance, float(time_ns))
        pick = Pick(
            line_key=key,
            trace=max(0, int(column)),
            time_ns=float(time_ns),
            distance_m=distance,
            depth_m=depth_m,
            velocity_m_ns=velocity_m_ns,
            stack_json=stack_json,
            note="",
            created=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        )
        self._pick_history.append(_PickAction("added", self._pick_store.write_pick(pick), pick))
        self._session.picks_changed.emit()
        return pick

    def derived_cut_pick_fields(
        self, key: str, distance_m: float, time_ns: float
    ) -> tuple[float | None, float | None]:
        """`(depth_m, velocity_m_ns)` for a pick on cut `key` at `time_ns`,
        from the cut's velocity (cut spec call 16), or `(None, None)` when
        its grid has neither a velocity nor a line to take one from.

        `distance_m` takes no part in the maths (a cut has one velocity):
        it is in the signature so a caller hands over a pick's whole
        position, as `derived_pick_fields` takes its trace. `KeyError` for
        a key that names no cut.
        """
        cut = self._session.cut_for_key(key)
        try:
            model = self._session.grid_depth_velocity(cut.grid_id)
        except KeyError:
            return (None, None)
        times = [time_ns]
        return (float(model.depth_at(times)[0]), float(model.velocity_at(times)[0]))

    def _pick_distance(self, line: Line, index: int) -> float | None:
        """Distance along the line at `index`, or None when the line has
        no distance axis at all. On a line drawn on its grid's ruler
        (`ruled_for`, kept, so following many picks places the line once) it
        is the metre on that ruler, as the profile draws it (M17c Plan B,
        spec §4.3); off one, the walked distance. `Line.distance_along()` raises
        `ValueError` for a time-triggered acquisition
        (`traces_per_metre <= 0`); `ProfileDock._safe_distance` and
        `SiteLayers._line_points` already treat that as a property of the
        file rather than an error. Time is the truth here, so a missing
        distance is a null field, not a refused pick.
        """
        if index < 0:
            # NumPy would wrap a negative index to the far end of the line;
            # a hand-edited trace below zero has no distance, like one past
            # the end.
            return None
        try:
            ruled = self._session.ruled_for(line)
            distance = line.distance_along() if ruled is None else ruled.distance
            return float(distance[index])
        except (ValueError, IndexError):
            return None

    def picks_for(self, key: str) -> list[Pick]:
        """Every pick on `key`, ordered by (trace, time).

        Empty rather than raising when no store is attached: this is read
        from a render slot, and a raise there reaches `qFatal()` in the
        CI container. Reading is not authoring, so unlike `add_pick`
        there is no invariant to protect -- a preview may show its own
        line's picks.
        """
        if self._pick_store is None:
            return []
        picks: list[Pick] = self._pick_store.picks_for(key)
        return picks

    def picks_with_ids(self, key: str) -> list[tuple[int, Pick]]:
        """`picks_for` with each pick's row id in the `picks` table, in the same order, so
        the profile can name the row a marker stands for (#36). Empty with no store."""
        if self._pick_store is None:
            return []
        rows: list[tuple[int, Pick]] = self._pick_store.pick_ids_for(key)
        return rows

    def delete_pick(self, key: str, fid: int) -> str:
        """Delete the pick in row `fid` of line or cut `key`, from the profile (#36), and
        return what the message bar says. Recorded for `undo_pick`, which puts the row
        back exactly.

        Refuses like `add_pick`, raising: `key` must be the working line or cut
        (ValueError), a store must be attached (RuntimeError), and `fid` must be one of
        `key`'s picks (LookupError). A pick with unsaved edits in the picks layer's edit
        buffer is refused too (ValueError): its row on disk is not what the user sees, the
        rule surfaces follow. Other picks can be deleted while the layer is being edited.
        `picks_changed` follows the delete; nothing is dirtied, as for `add_pick`.
        """
        if key != self._session.current_key:
            raise ValueError(
                f"a pick is deleted on the working line ({self._session.current_key!r}), "
                f"not {key!r}; "
                f"select the line on the map to work on it"
            )
        store = self._pick_store
        if store is None:
            raise RuntimeError("no pick store is attached to this session; cannot delete a pick")
        if all(row_fid != fid for row_fid, _ in store.pick_ids_for(key)):
            # LookupError, not KeyError: str() of a KeyError quotes its message.
            raise LookupError(f"{key} has no pick with id {fid}")
        if store.unsaved_among([fid]):
            raise ValueError(
                "this pick has unsaved edits on the map; "
                "save or discard the picks layer's edits first"
            )
        snapshot = store.take_pick(fid)
        self._pick_history.append(_PickAction("deleted", fid, snapshot.pick, snapshot))
        self._session.picks_changed.emit()
        place = self._pick_place(snapshot.pick)
        return f"Deleted the pick {place}. Ctrl+Z in the profile puts it back."

    def undo_pick(self) -> str:
        """Undo the newest pick action made from the profile this site session and return
        what the message bar says (#36). A delete is undone by putting the row back with
        every attribute it had; a pick made is undone by deleting its row, unless the row
        has since been removed, given a note or a surface, or has unsaved edits on the map
        -- then it is left alone, since undo could not give it back, and the entry is
        dropped all the same so the next Ctrl+Z goes on. `NOTHING_TO_UNDO` when the history
        is empty. Not limited to the working line: the message names the line or cut.

        A failed write raises and keeps a delete's entry, so the row can still come back.
        """
        if not self._pick_history:
            return NOTHING_TO_UNDO
        store = self._pick_store
        if store is None:
            raise RuntimeError("no pick store is attached to this session; cannot undo")
        action = self._pick_history[-1]
        place = self._pick_place(action.pick)
        if action.kind == "deleted":
            new = store.put_back(action.snapshot)
            self._pick_history.pop()
            # An older entry naming the row by its old id (the pick that made it) must
            # find it under the new one.
            self._pick_history = [
                dataclasses.replace(a, fid=new) if a.fid == action.fid else a
                for a in self._pick_history
            ]
            self._session.picks_changed.emit()
            return f"Put back the pick {place}."
        self._pick_history.pop()
        rows = store.pick_rows([action.fid])
        made = action.pick
        # The id must still name the pick that was made: a picks rebuild (a CRS change)
        # copies rows into a fresh table, so an id alone could name another pick.
        if not rows or (rows[0].pick.line_key, rows[0].pick.trace, rows[0].pick.created) != (
            made.line_key,
            made.trace,
            made.created,
        ):
            return f"The pick {place} was already removed; nothing to undo for it."
        now = rows[0].pick
        if (
            store.unsaved_among([action.fid])
            or now.note != action.pick.note
            or now.feature_id != action.pick.feature_id
        ):
            return (
                f"The pick {place} has been changed since it was made, "
                f"so it was left in place; right-click it to delete it."
            )
        store.take_pick(action.fid)
        self._session.picks_changed.emit()
        return f"Removed the pick {place}."

    def _pick_place(self, pick: Pick) -> str:
        """Where a pick is, for a message: its trace and time on a line, its distance
        and time on a cut, and the line's key or the cut's name."""
        key = pick.line_key
        if not is_cut_key(key):
            return f"at trace {pick.trace}, {pick.time_ns:.1f} ns on {key}"
        try:
            name = f"cut {self._session.cut_for_key(key).name}"
        except KeyError:
            name = key
        distance = 0.0 if pick.distance_m is None else pick.distance_m
        return f"at {distance:.2f} m, {pick.time_ns:.1f} ns on {name}"
