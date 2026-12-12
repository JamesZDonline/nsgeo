"""The magnetometer part of `SiteSession`: mag grids and files, and their steps.

Moved out of `session.py` (#306) as a mixin, so every call stays on the session
where its callers use it. `SiteSession` supplies what this reads: the signals
(`mag_changed`, `mag_steps_changed`, `processing_target_changed`,
`presets_changed`), the fields `_mag_live` and `_current_mag_grid`, and
`_require_site`, `grid`, `_set_dirty` and `root`. Like the rest of the session,
main-thread only.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from collections.abc import Sequence
from typing import Any

from nsgeo.geometry import Grid
from nsgeo.mag import MagFile, MagReadings, MagSetup, default_mag_stack
from nsgeo.processing import StepStack, build_step, default_params, step_instrument
from nsgeo.project import line_key

from nsgeo_qgis.line_edit import (
    CHANGED_ELSEWHERE,
    REMOVED,
    EditOutcome,
    LineEdit,
    Skipped,
    same_placement,
    traverse_row,
)


class MagSessionMixin:
    """`SiteSession`'s magnetometer API. Not usable on its own: see the module docstring."""

    # ---- the Processing panel's mag target (M19b) ---------------------------
    @property
    def current_mag_grid(self) -> str | None:
        """The mag grid the Processing panel shows, or None while it shows a line."""
        return self._current_mag_grid

    def open_mag_grid(self, grid_id: str) -> None:
        """Make a mag grid the Processing panel's target (the last chosen, a line
        or a mag grid, is shown). `KeyError` unless `grid_id` is a mag grid."""
        self._mag_grid(grid_id)
        self._current_mag_grid = grid_id
        self.processing_target_changed.emit()

    def leave_mag_grid(self) -> None:
        """Make the open line, or nothing, the Processing panel's target again:
        a click on a GPR grid in Survey (M22 walk C1), a line opening, the mag
        grid removed, the site closing."""
        if self._current_mag_grid is not None:
            self._current_mag_grid = None
            self.processing_target_changed.emit()

    # ---- magnetometer grids and files ---------------------------------------
    def mag_grids(self) -> list[Grid]:
        return [g for g in self._require_site().grids if g.instrument == "mag"]

    def mag_key(self, mag: MagFile) -> str:
        return line_key(mag.path, self.root, allow_absolute=True)

    def mag_files(self) -> list[MagFile]:
        return list(self._require_site().mag_files)

    def mag_file_on(self, grid_id: str) -> MagFile | None:
        for m in self._require_site().mag_files:
            if m.grid_id == grid_id:
                return m
        return None

    def mag_for_key(self, key: str) -> MagFile:
        for m in self._require_site().mag_files:
            if self.mag_key(m) == key:
                return m
        raise KeyError(f"no magnetometer file with key {key!r}")

    def set_mag_file(self, mag: MagFile) -> MagFile | None:
        """Put `mag` on its grid, replacing and returning that grid's file.
        The grid must exist and be a magnetometer grid; one file is never
        on two grids."""
        site = self._require_site()
        grid = next((g for g in site.grids if g.id == mag.grid_id), None)
        if grid is None:
            raise ValueError(f"mag file {mag.path.name} references unknown grid {mag.grid_id!r}")
        if grid.instrument != "mag":
            raise ValueError(
                f"mag file {mag.path.name} is on grid {mag.grid_id!r}, which is a GPR grid"
            )
        key = self.mag_key(mag)
        for other in site.mag_files:
            if other.grid_id != mag.grid_id and self.mag_key(other) == key:
                raise ValueError(f"{mag.path.name} is already on grid {other.grid_id!r}")
        old = self.mag_file_on(mag.grid_id)
        site.mag_files = [m for m in site.mag_files if m is not old] + [mag]
        self._set_dirty(True)
        self.mag_changed.emit()
        return old

    def edit_traverses(self, grid_id: str, edits: Sequence[LineEdit]) -> EditOutcome:
        """Write each edit's scale and destagger into `grid_id`'s file, one
        correction per traverse, as one change (mag plan B, Q6). A traverse is
        skipped, and named, when the grid no longer holds that file
        (`REMOVED`) or the traverse is no longer the one the table saw
        (`CHANGED_ELSEWHERE`). The file is swapped once, through
        `set_mag_file`, and only when something changed. `KeyError` for an
        unknown grid."""
        self._require_site()
        grid = self.grid(grid_id)
        mag = self.mag_file_on(grid_id)
        keys = [e.key for e in edits]
        if len(set(keys)) != len(keys):
            raise ValueError("a traverse may be edited only once per change")
        skipped: list[Skipped] = []
        scales = list(mag.scales) if mag is not None else []
        shifts = list(mag.shifts) if mag is not None else []
        now = mag.traverses(grid) if mag is not None else ()
        prefix = self.mag_key(mag) + "#" if mag is not None else None
        changed: list[str] = []
        for edit in edits:
            label = edit.seen.label or edit.key
            try:
                row = traverse_row(edit.key)
            except ValueError:
                row = -1
            if mag is None or prefix is None or not edit.key.startswith(prefix):
                skipped.append(Skipped(edit.key, label, REMOVED))
                continue
            if not 0 <= row < len(now) or not same_placement(now[row].placement, edit.seen):
                skipped.append(Skipped(edit.key, label, CHANGED_ELSEWHERE))
                continue
            placed = edit.placed(self._require_site().frames)
            if not edit.changes(self._require_site().frames):
                continue
            scales[row] = placed.scale
            shifts[row] = placed.travel_shift
            changed.append(edit.key)
        if changed and mag is not None:
            self.set_mag_file(dataclasses.replace(mag, scales=tuple(scales), shifts=tuple(shifts)))
        return EditOutcome(changed=tuple(changed), skipped=tuple(skipped))

    def change_mag_setup(
        self, grid_id: str, setup: MagSetup, *, every_file: bool = False
    ) -> list[str]:
        """Give `grid_id`'s file `setup`, or every mag file on the site when
        `every_file` (which also remembers `setup` for the next import). Each
        file keeps its scales and shifts. Returns the grid ids whose file
        changed; one `mag_changed` and one dirty mark, only when something did.
        `KeyError` for a grid with no file."""
        site = self._require_site()
        mag = self.mag_file_on(grid_id)
        if mag is None:
            raise KeyError(f"grid {grid_id!r} has no magnetometer file")
        targets = list(site.mag_files) if every_file else [mag]
        done = [m for m in targets if m.setup != setup]
        if every_file:
            self.remember_mag_setup(setup)
        if not done:
            return []
        swap = {id(m): dataclasses.replace(m, setup=setup) for m in done}
        site.mag_files = [swap.get(id(m), m) for m in site.mag_files]
        self._set_dirty(True)
        self.mag_changed.emit()
        return [m.grid_id for m in done]

    def remove_mag_file(self, key: str) -> None:
        site = self._require_site()
        gone = self.mag_for_key(key)
        site.mag_files = [m for m in site.mag_files if m is not gone]
        self._set_dirty(True)
        self.mag_changed.emit()

    def mag_setup(self) -> MagSetup | None:
        return self._require_site().mag_setup

    def remember_mag_setup(self, setup: MagSetup) -> None:
        site = self._require_site()
        if site.mag_setup == setup:
            return
        site.mag_setup = setup
        self._set_dirty(True)

    def mag_view(self) -> dict[str, Any]:
        return copy.deepcopy(self._require_site().mag_view)

    def set_mag_view(self, **fields: Any) -> None:
        """Merge the Mag panel's remembered choices; dirty only when changed."""
        site = self._require_site()
        new = {**site.mag_view, **copy.deepcopy(fields)}
        if new == site.mag_view:
            return
        site.mag_view = new
        self._set_dirty(True)

    # ---- mag steps (M19b) -------------------------------------------------
    def _mag_grid(self, grid_id: str) -> Grid:
        grid = self.grid(grid_id)  # KeyError for an unknown grid
        if grid.instrument != "mag":
            raise KeyError(f"grid {grid_id!r} is not a magnetometer grid")
        return grid

    def mag_steps(self, grid_id: str) -> list[dict[str, Any]]:
        """The grid's saved steps (a copy), or the default mag stack."""
        self._mag_grid(grid_id)
        saved = self._require_site().mag_stacks.get(grid_id)
        return copy.deepcopy(saved) if saved is not None else default_mag_stack()

    def mag_stack_for(self, grid_id: str) -> StepStack[MagReadings]:
        """A `StepStack` of the grid's steps. Its source is the grid's current file's
        readings, None with no file. The stack is shared and live: read it, and
        change the steps only through the `*_mag_step*` methods. It is built
        afresh when the steps, the file object or the file on disk (its size or
        time stamp) changed (#306). `OSError` when the file cannot be read."""
        dicts = self.mag_steps(grid_id)
        mag = self.mag_file_on(grid_id)
        text = json.dumps(dicts, sort_keys=True)
        stamp = None
        if mag is not None:
            stat = mag.path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
        live = self._mag_live.get(grid_id)
        if live is not None and live[1] is mag and live[2] == stamp and live[3] == text:
            return live[0]
        stack: StepStack[MagReadings] = StepStack.from_dicts(dicts)
        if mag is not None:
            stack.source = MagReadings(mag.readings(), mag.setup)
        self._mag_live[grid_id] = (stack, mag, stamp, text)
        return stack

    def _set_mag_steps(self, grid_id: str, dicts: list[dict[str, Any]]) -> None:
        StepStack.from_dicts(dicts)  # builds first: may raise, leaving the site untouched
        self._require_site().mag_stacks[grid_id] = dicts
        self._set_dirty(True)
        self.mag_steps_changed.emit(grid_id)

    def set_mag_step_enabled(self, grid_id: str, index: int, enabled: bool) -> None:
        dicts = self.mag_steps(grid_id)
        if dicts[index]["enabled"] == bool(enabled):
            return  # already in the requested state
        dicts[index]["enabled"] = bool(enabled)
        self._set_mag_steps(grid_id, dicts)

    def set_mag_step_params(self, grid_id: str, index: int, params: dict[str, Any]) -> None:
        dicts = self.mag_steps(grid_id)
        entry = dicts[index]
        entry["params"] = build_step(entry["step"], **{**entry["params"], **params}).params
        self._set_mag_steps(grid_id, dicts)

    def append_mag_step(self, grid_id: str, name: str) -> None:
        dicts = self.mag_steps(grid_id)
        if step_instrument(name) != "mag":
            raise ValueError(f"{name!r} is not a magnetometer step")
        step = build_step(name, **default_params(name))
        dicts.append({"step": name, "params": step.params, "enabled": True})
        self._set_mag_steps(grid_id, dicts)

    def remove_mag_step(self, grid_id: str, index: int) -> None:
        dicts = self.mag_steps(grid_id)
        del dicts[index]
        self._set_mag_steps(grid_id, dicts)

    def move_mag_step(self, grid_id: str, src: int, dst: int) -> None:
        dicts = self.mag_steps(grid_id)
        if not (0 <= src < len(dicts) and 0 <= dst < len(dicts)):
            raise IndexError(f"cannot move step {src} to {dst} in a stack of {len(dicts)}")
        if src == dst:
            return  # moving a step onto itself changes nothing
        dicts.insert(dst, dicts.pop(src))
        self._set_mag_steps(grid_id, dicts)

    def apply_mag_steps_to(self, source_grid: str, grid_ids: Sequence[str]) -> list[str]:
        """Copy `source_grid`'s steps onto every other mag grid in `grid_ids`, as one
        change. All or nothing: a grid that is not a mag grid raises `KeyError` with
        the site untouched. Returns the grids changed."""
        dicts = self.mag_steps(source_grid)
        targets = [g for g in dict.fromkeys(grid_ids) if g != source_grid]
        for grid_id in targets:
            self._mag_grid(grid_id)
        if not targets:
            return []
        site = self._require_site()
        for grid_id in targets:
            site.mag_stacks[grid_id] = copy.deepcopy(dicts)
        self._set_dirty(True)
        for grid_id in targets:
            self.mag_steps_changed.emit(grid_id)
        return targets

    def mag_preset_names(self) -> list[str]:
        return sorted(self._require_site().mag_presets)

    def save_mag_preset(self, name: str, grid_id: str) -> None:
        name = name.strip()
        if not name:
            raise ValueError("a preset needs a name")
        self._require_site().mag_presets[name] = self.mag_steps(grid_id)
        self._set_dirty(True)
        self.presets_changed.emit()

    def apply_mag_preset(self, name: str, grid_id: str) -> None:
        dicts = copy.deepcopy(self._require_site().mag_presets[name])
        self._mag_grid(grid_id)
        self._set_mag_steps(grid_id, dicts)

    def delete_mag_preset(self, name: str) -> None:
        self._require_site().mag_presets.pop(name, None)
        self._set_dirty(True)
        self.presets_changed.emit()
