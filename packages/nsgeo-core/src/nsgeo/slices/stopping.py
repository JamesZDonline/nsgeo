"""Stopping a plan or solve, and reporting how far it got.

Here, not in `curvature.py`: `interpolate.py` raises `SolveStopped` too, and
`curvature.py` imports `interpolate.py`.
"""

from __future__ import annotations

from collections.abc import Callable


class SolveStopped(Exception):
    """A plan or solve gave up because `should_stop` asked it to."""


def check(should_stop: Callable[[], bool] | None) -> None:
    """Raise `SolveStopped` when `should_stop` is given and asks to stop."""
    if should_stop is not None and should_stop():
        raise SolveStopped


def report(progress: Callable[[float], None] | None, fraction: float) -> None:
    """Hand `fraction` to `progress`, when one is given."""
    if progress is not None:
        progress(fraction)
