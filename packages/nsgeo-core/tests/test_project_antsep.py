"""A line's antenna separation (#296): taken from a converted file's header
when the line is imported, never when a saved project opens, and saved so
that an older build refuses the file rather than open it at 0 m."""

from __future__ import annotations

import dataclasses
import json

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line, Site
from nsgeo.project import (
    ANTENNA_SEP_SCHEMA_VERSION,
    READABLE_SCHEMA_VERSIONS,
    TRACK_ANCHOR_SCHEMA_VERSION,
    ProjectError,
    load_site,
    save_site,
)
from nsgeo.velocity import VelocityModel
from nsgeo.velocity_fit import StoredFit
from nsgeo.velocity_source import SourceFit, VelocitySource

from tests.dt1_data import write_dt1
from tests.synthetic import write_dzt

CONVERTED = (
    b" Converted from DT1:\r\nSTARTPOS=0.000\r\nFINALPOS=10.000\r\nUNITS=meters\r\n"
    b"FREQ=500\r\nANTSEP=0.230 PULSER VOLTAGE (V)=180\nDATA TYPE = I*2\n\x00"
)
GRID = Grid(
    id="G1",
    origin=(500.0, 700.0),
    azimuth=0.0,
    size_x=10.0,
    size_y=10.0,
    crs="EPSG:32616",
    default_spacing=0.5,
)


def _line(tmp_path, name="L0.DZT", *, converted=True, offset=0.0) -> Line:
    path = tmp_path / "data" / name
    path.parent.mkdir(exist_ok=True)
    write_dzt(
        path,
        np.zeros((256, 40), dtype=np.int32),
        antenna="not specified" if converted else "HS350US",
        text=CONVERTED if converted else None,
    )
    return Line.open(path, GridPlacement("G1", "y", offset, 0.0, 1, name))


def _fit(**model: float) -> StoredFit:
    return StoredFit(
        t0_ns=2.0,
        v_m_ns=0.12,
        v_stderr_m_ns=0.004,
        rms_ns=0.05,
        apex_trace=10,
        points=((8, 2.4), (10, 2.0), (12, 2.4)),
        fitted_at="2026-12-07T00:00:00+00:00",
        **model,
    )


def _save(tmp_path, *lines: Line) -> dict:
    out = tmp_path / "survey.nsgeo.json"
    save_site(Site(grids=[GRID], lines=list(lines)), out)
    return json.loads(out.read_text())


def test_a_new_line_takes_its_header_separation(tmp_path):
    line = _line(tmp_path)
    assert line.antenna_sep_m == pytest.approx(0.23)
    assert line.fit_antsep_m == pytest.approx(0.23)


def test_a_named_antennas_line_is_unset(tmp_path):
    line = _line(tmp_path, converted=False)
    assert line.antenna_sep_m is None
    assert line.fit_antsep_m == 0.0


def test_a_saved_line_without_the_key_opens_unset_even_with_a_header_separation(tmp_path):
    """An existing project opens with every line at 0 m, so no fit moves."""
    line = dataclasses.replace(_line(tmp_path), antenna_sep_m=None)
    doc = _save(tmp_path, line)
    assert "antenna_sep_m" not in doc["lines"][0]
    back = load_site(tmp_path / "survey.nsgeo.json").lines[0]
    assert back.header.antsep_m == pytest.approx(0.23)  # still offered from the header
    assert back.antenna_sep_m is None
    assert back.fit_antsep_m == 0.0


def test_the_separation_round_trips_and_saves_as_version_7(tmp_path):
    doc = _save(tmp_path, _line(tmp_path))
    assert doc["lines"][0]["antenna_sep_m"] == pytest.approx(0.23)
    assert (
        doc["schema_version"] == ANTENNA_SEP_SCHEMA_VERSION == TRACK_ANCHOR_SCHEMA_VERSION + 1 == 7
    )
    back = load_site(tmp_path / "survey.nsgeo.json").lines[0]
    assert back.antenna_sep_m == pytest.approx(0.23)


def test_an_explicit_zero_saves_without_a_new_version(tmp_path):
    line = dataclasses.replace(_line(tmp_path), antenna_sep_m=0.0)
    doc = _save(tmp_path, line)
    assert doc["lines"][0]["antenna_sep_m"] == 0.0
    assert doc["schema_version"] == 1
    assert load_site(tmp_path / "survey.nsgeo.json").lines[0].antenna_sep_m == 0.0


def test_a_site_without_separation_saves_as_before(tmp_path):
    a = dataclasses.replace(_line(tmp_path), antenna_sep_m=None)
    b = _line(tmp_path, "L1.DZT", converted=False, offset=0.5)
    doc = _save(tmp_path, a, b)
    assert doc["schema_version"] == 1
    assert all("antenna_sep_m" not in entry for entry in doc["lines"])


def test_a_fit_noting_a_separation_saves_as_version_7(tmp_path):
    line = dataclasses.replace(
        _line(tmp_path), antenna_sep_m=None, velocity_fits={"fit-1": _fit(antsep_m=0.23)}
    )
    assert _save(tmp_path, line)["schema_version"] == ANTENNA_SEP_SCHEMA_VERSION


def test_a_record_noting_a_separation_saves_as_version_7(tmp_path):
    member = SourceFit.of("data/L0.DZT", "fit-1", "L0", _fit(antsep_m=0.23, lead_ns=0.77))
    line = dataclasses.replace(
        _line(tmp_path),
        antenna_sep_m=None,
        velocity=VelocityModel.constant(0.12),
        velocity_source=VelocitySource.from_fits([member], "2026-12-07T00:00:00Z"),
    )
    assert _save(tmp_path, line)["schema_version"] == ANTENNA_SEP_SCHEMA_VERSION


def test_a_grids_record_noting_a_separation_saves_as_version_7(tmp_path):
    member = SourceFit.of("data/L0.DZT", "fit-1", "L0", _fit(antsep_m=0.23))
    grid = dataclasses.replace(
        GRID,
        velocity=VelocityModel.constant(0.12),
        velocity_source=VelocitySource.from_fits([member], None),
    )
    out = tmp_path / "survey.nsgeo.json"
    line = dataclasses.replace(_line(tmp_path), antenna_sep_m=None)
    save_site(Site(grids=[grid], lines=[line]), out)
    assert json.loads(out.read_text())["schema_version"] == ANTENNA_SEP_SCHEMA_VERSION


def test_version_7_is_readable():
    assert ANTENNA_SEP_SCHEMA_VERSION in READABLE_SCHEMA_VERSIONS


@pytest.mark.parametrize("bad", [-0.1, 5.5, "0.23", True, None, float("nan")])
def test_a_bad_saved_separation_is_refused_by_name(tmp_path, bad):
    doc = _save(tmp_path, _line(tmp_path))
    doc["lines"][0]["antenna_sep_m"] = bad
    out = tmp_path / "survey.nsgeo.json"
    out.write_text(json.dumps(doc))
    with pytest.raises(ProjectError, match="antenna separation"):
        load_site(out)


@pytest.mark.parametrize(("frequency", "named"), [(100.0, True), (None, False)])
def test_a_line_in_another_format_opens_unset_and_names_its_antenna_by_the_same_rule(
    tmp_path, frequency, named
):
    """Only a converted DZT's header text gives a separation: a DT1 line opens
    with none, as on main. Whether a header names its antenna is one rule for
    every format (a DT1 names it by its frequency)."""
    path = write_dt1(tmp_path / "L.DT1", np.zeros((80, 12), dtype=np.int16), frequency=frequency)
    line = Line.open(path, GridPlacement("G1", "y", 0.0, 0.0, 1, "L"))
    assert (line.antenna_sep_m, line.fit_antsep_m) == (None, 0.0)
    assert line.header.antenna_named is named
