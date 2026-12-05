"""The lines a lines cut reads: one grid's slice-source lines without the display steps (#215).

A lines cut (`CutSections` in mode "lines") reads the lines it crosses, not the
slice cube. Its source is the Slices panel's, as for a cube cut: the engine's
prepared lines, the preset they were prepared with (`SliceEngine.prepared_steps`,
captured when preparation was dispatched, never re-read from the site) and the
engine's time axis. Each line runs that preset without its display steps
(`nsgeo.slices.without_display_steps`: AGC and the amplitude transforms) and
without the panel's Transform, so the samples keep their sign, and is resampled
onto `engine.z`. The shared gain is taken over every one of those lines, so cuts
on a grid compare with one another and a cut's gain does not move when it is
redrawn.

* **One grid at a time.** `LinesHolding` holds one grid's lines, keyed by
  `lines_key`: the engine, its `preparation_generation` (which moves on every
  re-preparation, a placement, trim or grid edit included), its choice, its z
  axis and frame, and the steps kept. Reading another grid's lines lets go of
  the ones held, and `CutSections` drops them when the site closes or their key
  stops holding, so memory stays bounded to one grid's lines.
* **Where the lines are placed.** Tracks are the prepared lines' own `coords`
  (`Line.trace_coords_kept`, taken when the engine prepared them), in grid-local
  metres: placement, stretch-to-edges, destagger and trims are already in them.
* **Reuse.** When the preset leaves nothing out and the Transform is "none", the
  engine's prepared lines already are these lines, and nothing is processed again.
* **Cost.** Reading is paid on the GUI thread under a wait cursor, when a lines
  cut is opened, as the cube build is; a hover preview never reads (`read=False`).
  The key holds the z axis and the engine's preparation, so a depth-range edit or
  a Transform change in the Slices panel reads every line through its steps again,
  though only the resampling depends on z and nothing on the Transform. That is
  the plan's simple rule; holding the processed records apart from z would make
  those edits cheap at the cost of holding each line's full record.

**Measured** (2026-12-05, Sunnyside G1: 40 lines, preset `t1` without its AGC, 197 depths at
0.2165 ns; core calls as `_read` makes them, on a machine running other test suites):

* Reading the lines (each through its steps): 1.0 s; resampling and the shared gain: 0.16 s.
  The held lines take 43 MB, about the size of the engine's own prepared lines.
* A 20 m cut across all 40 lines once they are held: 23 ms, so a hover, a redraw or a new
  cut on the same grid costs no wait.

Qt only through `qgis.PyQt`.
"""

from __future__ import annotations

import itertools
import json
import weakref
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from nsgeo.model import line_record
from nsgeo.processing import StepStack, step_title
from nsgeo.slices import resample_onto, shared_gain, without_display_steps
from qgis.core import Qgis

from nsgeo_qgis.log import log as _log
from nsgeo_qgis.slices_engine import SliceEngine
from nsgeo_qgis.slices_plan import NO_TRANSFORM


@dataclass(frozen=True, eq=False)
class HeldLines:
    """One grid's source lines, processed without the display steps, on the engine's axis."""

    key: tuple[Any, ...]  # `lines_key` of the engine they were read from
    grid_id: str
    keys: tuple[str, ...]  # line keys, in the engine's prepared order
    tracks: tuple[np.ndarray, ...]  # (n, 2) grid-local metres, one per line
    trace_indices: tuple[np.ndarray | None, ...]
    resampled: tuple[np.ndarray, ...]  # (nz, n) float32 on the engine's z, signed
    gain: np.ndarray  # (nz,) the shared gain over every line here
    preset: str
    kept: tuple[dict[str, Any], ...]  # the preset's steps that ran, in order
    left_out: tuple[str, ...]  # the step names left out, in order


_SERIALS: weakref.WeakKeyDictionary[SliceEngine, int] = weakref.WeakKeyDictionary()
_NEXT_SERIAL = itertools.count(1)


def engine_serial(engine: SliceEngine) -> int:
    """A number for `engine` no other engine is given, even once it is gone.

    Not `id()`: an engine's `preparation_generation` starts again at 0, so a new
    engine at a freed address could match lines held for the old one.
    """
    serial = _SERIALS.get(engine)
    if serial is None:
        serial = _SERIALS[engine] = next(_NEXT_SERIAL)
    return serial


def lines_key(engine: SliceEngine) -> tuple[Any, ...]:
    """What a grid's held lines are made from. Cheap: it reads nothing."""
    kept, _ = without_display_steps(engine.prepared_steps)
    return (
        engine_serial(engine),
        engine.preparation_generation,
        engine.choice,
        engine.z,
        None if engine.frame is None else (engine.frame.origin, engine.frame.azimuth),
        json.dumps(kept, sort_keys=True, default=str),
    )


def left_out_titles(names: Sequence[str]) -> list[str]:
    """The steps left out, by the titles the Processing panel shows."""
    return [step_title(name) for name in names]


class LinesHolding:
    """Holds the lines of the one grid a lines cut last read."""

    def __init__(self, session: Any) -> None:
        self.session = session
        self._held: HeldLines | None = None

    @property
    def held(self) -> HeldLines | None:
        return self._held

    def held_for(self, engine: SliceEngine) -> HeldLines | None:
        """The lines held for `engine` as it stands now, or None. Reads nothing."""
        held = self._held
        if held is None or held.key != lines_key(engine):
            return None
        return held

    def read(self, engine: SliceEngine) -> HeldLines:
        """The engine's lines, read now unless already held; replaces whatever was held.

        Raises when no line can be read; a line that cannot is named in the log
        and left out, as the engine leaves a bad line out of the cube.
        """
        held = self.held_for(engine)
        if held is not None:
            return held
        self._held = None  # never two grids' lines at once
        held = self._read(engine)
        self._held = held
        return held

    def drop(self) -> None:
        self._held = None

    def _read(self, engine: SliceEngine) -> HeldLines:
        choice, frame, z = engine.choice, engine.frame, engine.z
        if choice is None or frame is None or z is None:
            raise RuntimeError("the slice source is not prepared")
        steps = engine.prepared_steps
        kept, left_out = without_display_steps(steps)
        reuse = not left_out and choice.transform == NO_TRANSFORM
        keys: list[str] = []
        tracks: list[np.ndarray] = []
        indices: list[np.ndarray | None] = []
        resampled: list[np.ndarray] = []
        failures: list[str] = []
        for prepared in engine.prepared_lines():
            try:
                if reuse:
                    data, t0, dt = prepared.data, prepared.t0_ns, prepared.dt_ns
                else:
                    record = line_record(self.session.line_for_key(prepared.key))
                    if record.n_traces != prepared.coords.shape[0]:
                        raise RuntimeError(
                            f"{record.n_traces} traces, but {prepared.coords.shape[0]} placed; "
                            "the line changed since the Slices panel prepared it"
                        )
                    stack = StepStack.from_dicts([dict(s) for s in kept])
                    stack.source = record
                    result = stack.result()
                    data, t0, dt = result.data, result.t0_ns, result.dt_ns
                resampled.append(resample_onto(data, t0, dt, z))
                tracks.append(frame.to_local(prepared.coords))
                indices.append(prepared.trace_index)
                keys.append(prepared.key)
            except Exception as exc:  # noqa: BLE001 -- one bad line must not lose the rest
                failures.append(f"{prepared.key}: {exc}")
        for message in failures:
            _log(f"left out of a lines cut: {message}", Qgis.MessageLevel.Warning)
        if not resampled:
            reason = failures[0] if failures else "the slice source has no lines"
            raise RuntimeError(reason)
        return HeldLines(
            key=lines_key(engine),
            grid_id=choice.grid_id,
            keys=tuple(keys),
            tracks=tuple(tracks),
            trace_indices=tuple(indices),
            resampled=tuple(resampled),
            gain=shared_gain(resampled, z.dz_ns),
            preset=choice.preset,
            kept=tuple(kept),
            left_out=tuple(left_out),
        )
