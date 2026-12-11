"""Qt-free copy and reach rules for the Edit lines panel (#299).

Which selected lines each control changes, the line of text that says so, what a
value box shows for several lines, and the help text under each control. No Qt
and no `qgis` imports, so all of it runs on the normal CI matrix.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from nsgeo.destagger import GPS

from .line_edit import SAME_M, SCALE_NOTE

MAG = "mag"

CONTROLS = (
    "scale",
    "fit",
    "destagger",
    "measure",
    "start",
    "snap",
    "shift",
    "flip",
    "move",
    "order",
    "spacing",
    "smooth",
)

ALL, SOME, NONE = "all", "some", "none"

ORDER_HINT = (
    "If a line needs both, set Scale before Destagger: a wheel that reads short looks like stagger."
)
CANCEL_NOTE = "Cancel puts back the values from when you opened Edit lines."

HELP: dict[str, str] = {
    "scale": (
        "Grid metres per metre the wheel recorded. For a wheel that reads long or short. "
        "1 = as recorded."
    ),
    "fit": (
        "Sets Scale and Line start so the first and last traces sit on the grid's edges. "
        "Leave out lines that stopped short."
    ),
    "destagger": (
        "Moves every trace forward along the way the line was walked. For features that "
        "jump back and forth between lines walked out and back."
    ),
    "measure": (
        "Works it out from the data. Most lines get the grid's value; "
        "a line that clearly differs gets its own."
    ),
    "start": "Change it only when it was recorded wrong.",
    "snap": "Puts Line start on the edge the line was walked from.",
    "shift": "Across the grid, e.g. when the lines were laid from the wrong tape mark.",
    "flip": "Reverses the direction walked; the line keeps its inset from its edge.",
    "move": "Puts the lines on another grid. A GPS line stays where its track put it.",
    "order": "The order the Survey panel lists them in.",
    "spacing": (
        "True distance draws each trace where the GPS put it, with gaps where the cart was "
        "carried. Even spreads the traces one per column."
    ),
    "smooth": (
        "Lines without an RTK fix only: averages each fix with those within half this "
        "distance. 0 = as recorded."
    ),
    "mag_scale": (
        "Grid metres per metre walked. Type a stretch when the walk was shorter or longer "
        "than the grid."
    ),
    "mag_destagger": (
        "Moves each traverse along the way it was walked, so out and return traverses "
        "move opposite ways."
    ),
    "mag_measure": (
        "Works it out from the grid's own readings: each traverse against its neighbours "
        "walked the other way."
    ),
}


@dataclass(frozen=True)
class RowFacts:
    """What the reach rules need to know about one selected row."""

    key: str
    label: str
    kind: str  # TAPE, GPS or MAG
    smoothable: bool = False
    has_length: bool = True
    fitted_scale: float | None = None  # the Scale Fit would give a tape line
    # why Measure leaves this row out (GPS: at an angle, too short; any row: on another grid)
    measure_skip: str = ""


@dataclass(frozen=True)
class Reach:
    applies: int
    selected: int
    tone: str
    text: str


def _skip_reason(control: str, row: RowFacts) -> str | None:
    """Why `control` leaves `row` alone, or None when it reaches it."""
    kind = row.kind
    if control == "scale":
        return "GPS" if kind == GPS else None
    if control == "fit":
        if kind == GPS:
            return "GPS"
        return None if row.has_length else "no recorded length"
    if control == "destagger":
        return None
    if control == "measure":
        return row.measure_skip or None
    if control in ("start", "snap", "shift", "flip"):
        return "GPS" if kind == GPS else None
    if control in ("move", "order"):
        return None
    if control == "spacing":
        return None if kind == GPS else "tape"
    # smooth
    if kind == GPS:
        return None if row.smoothable else "RTK"
    return "tape"


def _who(rows: Sequence[RowFacts]) -> str:
    if len(rows) <= 2:
        return " and ".join(r.label for r in rows)
    return f"{len(rows)} lines"


def reach(control: str, rows: Sequence[RowFacts], *, compared: int = 0) -> Reach:
    """Which of `rows` a control changes, and the line of text that says so."""
    if control not in CONTROLS:
        raise ValueError(f"unknown control {control!r}")
    selected = len(rows)
    if not selected:
        return Reach(0, 0, NONE, "")
    reached: list[RowFacts] = []
    skipped: dict[str, list[RowFacts]] = {}
    for row in rows:
        why = _skip_reason(control, row)
        if why is None:
            reached.append(row)
        else:
            skipped.setdefault(why, []).append(row)
    applies = len(reached)
    traverses = all(r.kind == MAG for r in rows)
    if control == "measure":
        noun = "traverses" if traverses else "lines"
        text = f"fills {applies} of {selected} · compares all {compared} {noun}"
    else:
        text = f"{applies} of {selected}"
        if traverses:
            text += " traverses"
    if skipped:
        text += " · skips " + ", ".join(f"{_who(g)} ({why})" for why, g in skipped.items())
    if control == "fit":
        stretched = [
            r
            for r in reached
            if r.fitted_scale is not None and abs(r.fitted_scale - 1.0) > SCALE_NOTE
        ]
        if len(stretched) >= 3:
            text += f" · {len(stretched)} lines would stretch more than 20%"
        else:
            for r in stretched:
                text += f" · {r.label} would stretch ×{r.fitted_scale:.2f}"
    tone = ALL if applies == selected else NONE if applies == 0 else SOME
    return Reach(applies, selected, tone, text)


def box_text(values: Sequence[float], decimals: int, *, word: bool = False) -> tuple[str, str]:
    """(text, placeholder) for a value box showing `values`: one value, or the range."""
    if not values:
        return "", ""
    lo, hi = min(values), max(values)
    if hi - lo <= SAME_M:
        return f"{lo:.{decimals}f}", ""
    if word:
        return "", "mixed"
    return "", f"{lo:.{decimals}f} – {hi:.{decimals}f} (mixed)"


def _finite(text: str, message: str) -> float:
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError:
        raise ValueError(message) from None
    if not math.isfinite(value):  # nan, inf and 1e999 parse, but are not values
        raise ValueError(message)
    return value


def parse_scale(text: str) -> float:
    """A Scale typed in a box or cell: a number above 0, `,` as the decimal point."""
    message = f"{text!r} is not a scale above 0; unchanged"
    value = _finite(text, message)
    if value <= 0:
        raise ValueError(message)
    return value


def parse_number(text: str) -> float:
    """A Start, Destagger or Offset typed in a box or cell: any finite number."""
    return _finite(text, f"{text!r} is not a number; unchanged")


def parse_smooth(text: str) -> float:
    """A Smooth typed in a cell: 0 m or more."""
    message = f"{text!r} is not a smoothing of 0 m or more; unchanged"
    value = _finite(text, message)
    if value < 0:
        raise ValueError(message)
    return value
