"""CSV text for the velocity dialog's fit table. Pure: no Qt, no QGIS.

Numbers are written at the precision the table shows (the core's
`velocity_number` and `rdp_number`), so a spreadsheet agrees with the
dialog. A number the dialog does not show -- a fit across a carry, a line
with no distance calibration -- is an empty field.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass

from nsgeo.velocity_display import (
    rdp_from_velocity,
    rdp_number,
    rdp_sigma,
    velocity_number,
)


@dataclass(frozen=True)
class FitRow:
    line: str  # the label, never starred
    fit_id: str
    apex_ns: float
    apex_trace: int
    apex_distance_m: float | None  # None: the line has no distance calibration
    v_m_ns: float | None  # None (with sigma and rms): the fit crosses a carry
    v_sigma_m_ns: float | None
    rms_ns: float | None
    points: int
    flag: str


CSV_HEADER: tuple[str, ...] = (
    "line",
    "fit",
    "apex_ns",
    "apex_trace",
    "apex_distance_m",
    "v_m_ns",
    "v_sigma_m_ns",
    "rdp",
    "rdp_sigma",
    "rms_ns",
    "points",
    "flag",
)


def _fields(row: FitRow) -> list[str]:
    v, sigma = row.v_m_ns, row.v_sigma_m_ns
    return [
        row.line,
        row.fit_id,
        f"{row.apex_ns:.1f}",
        str(row.apex_trace),
        "" if row.apex_distance_m is None else f"{row.apex_distance_m:.2f}",
        "" if v is None else velocity_number(v),
        "" if sigma is None else velocity_number(sigma),
        "" if v is None else rdp_number(rdp_from_velocity(v)),
        "" if v is None or sigma is None else rdp_number(rdp_sigma(v, sigma)),
        "" if row.rms_ns is None else f"{row.rms_ns:.2f}",
        str(row.points),
        row.flag,
    ]


def fits_csv(rows: Iterable[FitRow]) -> str:
    """The header and one line per fit, written by the csv module."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_HEADER)
    for row in rows:
        writer.writerow(_fields(row))
    return out.getvalue()


def csv_file_name(name: str) -> str:
    """`<name>-velocity-fits.csv`, with anything unsafe in a file name made `_`."""
    return re.sub(r"[^\w.-]", "_", name) + "-velocity-fits.csv"
