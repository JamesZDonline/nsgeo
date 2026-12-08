"""What a cut's section is made of: its source, the section itself and its cache entry.

Split from `cut_sections.py` (#171 §5); `CutSections` there is what uses them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import numpy as np
from nsgeo.slices import FinishSettings, SectionColumns, ZAxis

from nsgeo_qgis.slices_engine import SliceEngine
from nsgeo_qgis.slices_plan import SliceFinish


@dataclass(frozen=True)
class CutSource:
    """Where a section's values come from, as the Slices panel stands now."""

    grid_id: str
    scope: str  # "grid" or "site"
    engine: SliceEngine
    finish: SliceFinish
    settings: FinishSettings
    palette: str
    unipolar: bool


@dataclass(frozen=True)
class CutSection:
    """One cut's section, ready to draw."""

    key: str
    values: np.ndarray  # (nz, n) float32, NaN where blank
    z: ZAxis
    columns: SectionColumns
    method: str  # the method drawn: "kriging" while it stands in for minimum curvature
    standing_in: bool
    solved: tuple[int, int]  # (depths done, depths in all) of the real minimum-curvature solve
    source: CutSource
    provenance_json: str
    #: The solve failed and waits for the cut to be reopened or its inputs to change (#171 §5).
    stopped: bool = False
    #: "slice" (read from the cube) or "lines" (read from the lines it crosses, #215).
    mode: str = "slice"
    #: How many lines a lines section crosses; 0 for a slice section.
    crossed: int = 0


def _solved_provenance(provenance_json: str) -> str:
    """A kriging stand-in's provenance, relabelled as the minimum curvature it stood in for."""
    doc = json.loads(provenance_json)
    doc["finish"]["method"] = "min_curvature"
    doc.pop("standing_in_for", None)
    return json.dumps(doc)


@dataclass
class _Entry:
    """A cached section and what it was made from.

    `stamp` is everything that changes its ROWS; `shown` is what only changes
    how it is labelled or coloured (the palette, the cut's name). A solve and
    its solved depths belong to the stamp, so a recolour or a rename keeps them
    (cut spec §4.7: a solved section stays while the source and settings hold).
    """

    stamp: tuple[Any, ...]
    shown: tuple[Any, ...]
    section: CutSection
    levels: set[int]
