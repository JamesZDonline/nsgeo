"""Holding the cubes a cut builds on a streaming engine, and remembering builds that failed.

Split from `cut_sections.py` (#171 §5): `_CubeHolding` is a mixin of `CutSections`,
whose `__init__` makes the state it reads (cut spec §5; M15 final review, I2).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from qgis.core import Qgis

from nsgeo_qgis.cut_section_data import CutSource
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.slices_engine import SliceEngine
from nsgeo_qgis.slices_plan import DEFAULT_BUDGET_BYTES

if TYPE_CHECKING:
    from nsgeo.model import Cut


@dataclass(frozen=True)
class _Failure:
    """A cube build that failed, and what it was tried against."""

    engine: SliceEngine
    preparation: int
    frame: Any
    z: Any
    opens: int  # the session's `open_serial` when it was written
    reason: str


class _CubeHolding:
    """Which streaming engine's cube each cut reads, and which builds failed."""

    if TYPE_CHECKING:  # made by `CutSections.__init__`
        _streamed: dict[str, SliceEngine]
        _failed: dict[str, _Failure]

        def _cut(self, key: str) -> Cut | None: ...
        def source_for(self, grid_id: str) -> CutSource | None: ...

    @staticmethod
    def _too_big(source: CutSource) -> bool:
        """Whether the source's engine streams because its cube would not fit the budget."""
        engine = source.engine
        return engine.mode == "streaming" and engine.estimate.total_bytes > DEFAULT_BUDGET_BYTES

    def _failure_for(self, key: str, engine: SliceEngine) -> str | None:
        """The reason a build failed for this cut on this engine, while neither the
        engine, its preparation, frame or z have changed since; None when it may be tried."""
        failed = self._failed.get(key)
        if failed is None:
            return None
        if (
            failed.engine is engine
            and failed.preparation == engine.preparation_generation
            and failed.frame == engine.frame
            and failed.z == engine.z
        ):
            return failed.reason
        del self._failed[key]
        return None

    def _unhold_other(self, key: str, engine: SliceEngine) -> None:
        """Let go of the engine recorded for `key` when it is not `engine`, unless
        another cut still reads it."""
        old = self._streamed.get(key)
        if old is None or old is engine:
            return
        del self._streamed[key]
        if not any(old is other for other in self._streamed.values()):
            self._drop_cube_of(old)

    def _hold(self, key: str, engine: SliceEngine) -> None:
        """Record that `key` reads `engine`'s cube. An earlier engine recorded for the
        same key is let go of, unless another cut still reads it, so a cut that
        moves between engines never strands a cube (M15 final review, I2)."""
        old = self._streamed.get(key)
        self._streamed[key] = engine
        if old is None or old is engine:
            return
        if any(old is other for other in self._streamed.values()):
            return
        self._drop_cube_of(old)

    @staticmethod
    def _drop_cube_of(engine: SliceEngine) -> None:
        try:
            if engine.mode == "streaming":  # a resident engine's cube is never ours to drop
                engine.drop_cube()
        except Exception as exc:  # noqa: BLE001 -- an engine already disposed
            _log(f"could not drop a cut's cube: {exc}", Qgis.MessageLevel.Warning)

    def _release_cubes(self, only: str | None = None) -> None:
        """Drop the cube of each streaming engine that no cut reads any more.

        A streaming engine builds its cube only because a cut asked for it, so
        it is let go when a cut on another engine opens (`only` is that cut:
        no other reads), the cut is deleted, its source moves or the site
        closes. The working item moving to a line is not one of these: the
        cube and the solve stay for the way back. A resident engine's cube is
        the engine's own choice and is never touched here (cut spec §5).
        """
        keep: list[SliceEngine] = []
        if only:
            cut = self._cut(only)
            source = None if cut is None else self.source_for(cut.grid_id)
            if source is not None:
                keep.append(source.engine)  # the cut now open may share the engine
        gone: list[SliceEngine] = []
        for key, engine in list(self._streamed.items()):
            cut = self._cut(key)
            reads = cut is not None and (only is None or key == only)
            source = self.source_for(cut.grid_id) if reads and cut is not None else None
            if source is not None and source.engine is engine:
                keep.append(engine)
            else:
                del self._streamed[key]
                gone.append(engine)
        for engine in gone:
            if any(engine is other for other in keep):
                continue
            keep.append(engine)  # dropped once, not once per cut
            self._drop_cube_of(engine)
