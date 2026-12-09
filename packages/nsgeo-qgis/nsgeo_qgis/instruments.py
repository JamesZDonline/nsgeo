"""Which instruments a site has surveyed, for the Map panel's switch (#244)."""

from __future__ import annotations

from nsgeo.geometry.grid import INSTRUMENTS

from nsgeo_qgis.session import SiteSession

#: What the switch calls each instrument.
LABELS: dict[str, str] = {"gpr": "GPR", "mag": "Magnetometer"}


def present(session: SiteSession) -> list[str]:
    """The instruments with a grid on the open site, in `INSTRUMENTS` order.
    "gpr" is also there when any line is on no grid (GPS lines can be). `[]`
    when no site is open."""
    site = session.site
    if site is None:
        return []
    have = {g.instrument for g in site.grids}
    if any(line.placement.grid_id is None for line in site.lines):
        have.add("gpr")
    return [key for key in INSTRUMENTS if key in have]
