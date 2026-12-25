"""Elevation in the project file (M20, #216): a grid's setting and a line's
ground, written only when set, under a version an older build refuses."""

from __future__ import annotations

import dataclasses
import json
import math

import numpy as np
import pytest
from nsgeo.elevation import GPS, RASTER, ElevationSetting, Ground, ground_stamp
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.geometry.track import TrackFix, TrackPlacement
from nsgeo.model.cut import Cut
from nsgeo.model.survey import Line, Site
from nsgeo.project import (
    ANTENNA_SEP_SCHEMA_VERSION,
    ELEVATION_SCHEMA_VERSION,
    READABLE_SCHEMA_VERSIONS,
    ProjectError,
    load_site,
    save_site,
)

from tests.synthetic import write_dzt

GRID = Grid(
    id="G1",
    origin=(500.0, 700.0),
    azimuth=12.5,
    size_x=10.0,
    size_y=10.0,
    crs="EPSG:32616",
    default_spacing=0.5,
)
SETTING = ElevationSetting(
    on=True,
    source=RASTER,
    raster_name="Test DEM",
    raster_path="/dem/test.tif",
    unit="us-ft",
    datum="NAVD88 height",
    fill_m=1.5,
    antenna_m=0.4,
)


def _path(tmp_path, name="L0.DZT", n_traces=40):
    path = tmp_path / "data" / name
    path.parent.mkdir(exist_ok=True)
    write_dzt(path, np.zeros((64, n_traces), dtype=np.int32))
    return path


def _tape(tmp_path, name="L0.DZT", offset=0.0) -> Line:
    return Line.open(_path(tmp_path, name), GridPlacement("G1", "y", offset, label=name))


def _walked(tmp_path, name="P0.DZT") -> Line:
    def fix(trace, **change):
        values = {"x": 500.0 + trace / 60.0, "y": 700.0, "lat": 45.0, "lon": 10.0}
        return TrackFix(trace=trace, alt_m=200.0 + 0.01 * trace, **{**values, **change})

    nowhere = fix(30, x=math.nan, y=math.nan, lat=math.nan, lon=math.nan, quality=1)
    fixes = (fix(0), fix(20), nowhere, fix(39))
    return Line.open(_path(tmp_path, name), TrackPlacement(fixes, "EPSG:32616", "G1"))


def _grounded(line: Line, grid: Grid, setting: ElevationSetting) -> Line:
    values = 166 + 0.077 * 0.018 * np.arange(line.n_traces)
    values[5:9] = np.nan
    filled = np.zeros(line.n_traces, dtype=bool)
    filled[9:11] = True
    stamp = ground_stamp(line, {grid.id: grid}, setting)
    ground = Ground.build(values, filled, setting.source, stamp)
    return dataclasses.replace(line, ground=ground)


def _save(tmp_path, site: Site) -> dict:
    out = tmp_path / "survey.nsgeo.json"
    save_site(site, out)
    return json.loads(out.read_text())


def _load(tmp_path) -> Site:
    return load_site(tmp_path / "survey.nsgeo.json")


def test_a_site_without_elevation_saves_the_same_bytes(tmp_path):
    site = Site(
        grids=[GRID],
        lines=[dataclasses.replace(_tape(tmp_path), antenna_sep_m=0.23), _walked(tmp_path)],
        cuts=[Cut("c1", "Cut 1", "G1", ((0.0, 0.0), (1.0, 1.0)))],
    )
    doc = _save(tmp_path, site)
    assert doc["schema_version"] == ANTENNA_SEP_SCHEMA_VERSION == 8
    text = (tmp_path / "survey.nsgeo.json").read_text()
    assert '"elevation"' not in text and '"ground"' not in text
    loaded = _load(tmp_path)
    assert loaded.grids[0].elevation is None
    assert [line.ground for line in loaded.lines] == [None, None]


@pytest.mark.parametrize("on", [True, False])
def test_a_setting_saves_as_version_9_and_comes_back_equal(tmp_path, on):
    grid = dataclasses.replace(GRID, elevation=dataclasses.replace(SETTING, on=on))
    doc = _save(tmp_path, Site(grids=[grid], lines=[_tape(tmp_path)]))
    assert doc["schema_version"] == ELEVATION_SCHEMA_VERSION == ANTENNA_SEP_SCHEMA_VERSION + 1 == 9
    assert ELEVATION_SCHEMA_VERSION in READABLE_SCHEMA_VERSIONS
    assert "ground" not in doc["lines"][0]
    loaded = _load(tmp_path)
    assert loaded.grids[0].elevation == grid.elevation
    assert loaded.lines[0].ground is None


@pytest.mark.parametrize("make", [_tape, _walked])
def test_the_ground_and_its_stamp_survive_a_save_and_reopen(tmp_path, make):
    setting = dataclasses.replace(SETTING, source=GPS if make is _walked else RASTER)
    grid = dataclasses.replace(GRID, elevation=setting)
    line = _grounded(make(tmp_path), grid, setting)
    doc = _save(tmp_path, Site(grids=[grid], lines=[line]))
    assert set(doc["lines"][0]["ground"]) == {"source", "stamp", "n_traces", "runs", "filled"}
    loaded = _load(tmp_path)
    back = loaded.lines[0]
    assert back.ground == line.ground
    assert back.ground.at_traces().tobytes() == line.ground.at_traces().tobytes()
    assert ground_stamp(back, loaded.frames, loaded.grids[0].elevation) == back.ground.stamp


def test_a_ground_for_another_number_of_traces_is_dropped_and_noted(tmp_path):
    grid = dataclasses.replace(GRID, elevation=SETTING)
    line = _grounded(_tape(tmp_path), grid, SETTING)
    _save(tmp_path, Site(grids=[grid], lines=[line]))
    _path(tmp_path, n_traces=30)
    loaded = _load(tmp_path)
    assert loaded.lines[0].ground is None
    assert loaded.load_notes == [
        "L0.DZT: its stored ground was for 40 traces, and the file holds 30, so it was dropped."
    ]


def _edited(tmp_path, edit) -> None:
    grid = dataclasses.replace(GRID, elevation=SETTING)
    line = _grounded(_tape(tmp_path), grid, SETTING)
    doc = _save(tmp_path, Site(grids=[grid], lines=[line]))
    edit(doc)
    (tmp_path / "survey.nsgeo.json").write_text(json.dumps(doc))


def _set(target, key, value):
    def edit(doc):
        target(doc)[key] = value

    return edit


def _setting(doc):
    return doc["grids"][0]["elevation"]


def _ground_doc(doc):
    return doc["lines"][0]["ground"]


@pytest.mark.parametrize(
    "edit",
    [
        _set(_setting, "unit", "yd"),
        _set(_setting, "fill_m", 10**400),
        _set(lambda doc: doc["grids"][0], "elevation", []),
    ],
    ids=["unit", "huge", "list"],
)
def test_a_malformed_setting_is_refused(tmp_path, edit):
    _edited(tmp_path, edit)
    with pytest.raises(ProjectError, match="grid 'G1'"):
        _load(tmp_path)


@pytest.mark.parametrize(
    "edit",
    [
        _set(_ground_doc, "runs", [[[0, math.nan]]]),
        _set(_ground_doc, "runs", [[[20, 1.0]], [[3, 1.0]]]),
        _set(_ground_doc, "runs", [[[3, 1.0], [2, 1.0]]]),
        _set(_ground_doc, "runs", [[[40, 1.0]]]),
        _set(lambda doc: doc["lines"][0], "ground", []),
    ],
    ids=["non-finite", "runs-out-of-order", "traces-out-of-order", "past-the-end", "list"],
)
def test_a_malformed_ground_is_refused(tmp_path, edit):
    _edited(tmp_path, edit)
    with pytest.raises(ProjectError, match="line 'data/L0.DZT'"):
        _load(tmp_path)
