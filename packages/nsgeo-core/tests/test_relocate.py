"""Opening a site whose data files have moved (#317).

Every site here is laid out under `tmp_path` like a site whose data was on an
external drive: the site folder (`site/`) holds `survey.nsgeo.json`, and the
radar and mag files sit in `drive/Survey/`, outside it, so they are saved by
absolute path. "Moving the drive" renames `drive/Survey` to another folder.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.mag import MagFile, MagSetup
from nsgeo.model.survey import Line, Site
from nsgeo.processing import StepStack, build_step
from nsgeo.project import (
    MissingFile,
    MissingFilesError,
    ProjectError,
    line_key,
    load_site,
    save_site,
)
from nsgeo.velocity_fit import StoredFit
from nsgeo.velocity_source import SourceFit, VelocitySource

from tests.mag_data import write_grad601
from tests.synthetic import write_dzt

N_TRACES = 60


def _fit() -> StoredFit:
    return StoredFit(
        t0_ns=18.4,
        v_m_ns=0.0984,
        v_stderr_m_ns=0.0041,
        rms_ns=0.31,
        apex_trace=30,
        points=((20, 21.2), (30, 18.6), (40, 21.9)),
        fitted_at="2026-10-22T14:02:11Z",
    )


def _write_line(path: Path, n_traces: int = N_TRACES) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_dzt(path, np.zeros((512, n_traces), dtype=np.int32))
    return path


def _saved_site(tmp_path: Path) -> Path:
    """A site with three lines in `drive/Survey/GRID1` and a mag file in
    `drive/Survey/mag`, saved by absolute path. Line 0 has a processing stack,
    a velocity record and is named in a cube, a slice source and the grid's
    velocity record, so every place a line key is written is exercised."""
    survey = tmp_path / "drive" / "Survey"
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    grid = Grid("G1", (500.0, 700.0), 0.0, 20.0, 20.0, "EPSG:32616", 0.5)
    mag_grid = Grid("M", (0.0, 0.0), 0.0, 30.0, 30.0, "EPSG:32616", 0.5, instrument="mag")
    lines = [
        Line.open(
            _write_line(survey / "GRID1" / f"L{i}.DZT"),
            GridPlacement("G1", "y", i * 0.5, 0.0, 1, label=f"line {i}"),
        )
        for i in range(3)
    ]
    root = site_dir.resolve()
    keys = [line_key(ln.path, root, allow_absolute=True) for ln in lines]
    fit = _fit()
    record = VelocitySource.from_fits([SourceFit.of(keys[0], "f1", "line 0", fit)], None)
    lines[0] = dataclasses.replace(lines[0], velocity_fits={"f1": fit}, velocity_source=record)
    grid = dataclasses.replace(grid, velocity_source=record)
    (survey / "mag").mkdir()
    mag_path = write_grad601(survey / "mag" / "a.dat", np.ones((4, 16)))
    mag = MagFile.open(mag_path, "M", MagSetup())
    mag = dataclasses.replace(mag, shifts=(0.0, 0.0, 0.0, 0.25))
    site = Site(grids=[grid, mag_grid], lines=lines, mag_files=[mag])
    stack = StepStack()
    stack.append(build_step("dewow", window_ns=5.0))
    site.stacks = {keys[0]: stack}
    site.cubes = {"c1": {"grid_id": "G1", "lines": [keys[0], keys[1]], "array": "c1.npz"}}
    site.slice_sources = {"G1": {"preset": "p", "lines": [keys[0], keys[2]]}}
    json_path = site_dir / "survey.nsgeo.json"
    save_site(site, json_path, allow_absolute=True)
    return json_path


def _move(tmp_path: Path, new: str = "local/Survey") -> Path:
    """Move `drive/Survey` to `new` under `tmp_path`, as copying it off the drive would."""
    target = tmp_path / new
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tmp_path / "drive" / "Survey"), str(target))
    return target


def _stored(json_path: Path) -> list[str]:
    doc = json.loads(json_path.read_text())
    return [e["path"] for e in doc["lines"]] + [e["path"] for e in doc["mag_files"]]


# ---- load_site --------------------------------------------------------------


def test_a_moved_site_lists_every_missing_file(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    with pytest.raises(MissingFilesError) as caught:
        load_site(json_path)
    missing = caught.value.missing
    assert [m.kind for m in missing] == ["line", "line", "line", "mag"]
    assert [m.stored for m in missing] == _stored(json_path)
    assert [m.label for m in missing] == ["line 0", "line 1", "line 2", "M"]
    assert missing[0].expected == tmp_path / "drive" / "Survey" / "GRID1" / "L0.DZT"
    assert isinstance(caught.value, ProjectError)
    assert str(caught.value).startswith("referenced file does not exist")


def test_one_missing_file_among_present_ones_is_listed_alone(tmp_path):
    json_path = _saved_site(tmp_path)
    (tmp_path / "drive" / "Survey" / "GRID1" / "L1.DZT").unlink()
    with pytest.raises(MissingFilesError) as caught:
        load_site(json_path)
    assert [m.label for m in caught.value.missing] == ["line 1"]


def test_relocated_paths_open_the_site_with_the_new_files(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    relocated = {
        stored: moved / Path(stored).relative_to(tmp_path / "drive" / "Survey")
        for stored in _stored(json_path)
    }
    site = load_site(json_path, relocated=relocated)
    assert [ln.path for ln in site.lines] == [moved / "GRID1" / f"L{i}.DZT" for i in range(3)]
    assert site.mag_files[0].path == moved / "mag" / "a.dat"
    assert site.mag_files[0].shifts == (0.0, 0.0, 0.0, 0.25)


def test_every_reference_to_a_relocated_line_follows_its_new_key(tmp_path):
    json_path = _saved_site(tmp_path)
    old = [
        line_key(Path(p), json_path.parent.resolve(), allow_absolute=True)
        for p in _stored(json_path)
    ]
    moved = _move(tmp_path)
    relocated = {
        stored: moved / Path(stored).relative_to(tmp_path / "drive" / "Survey")
        for stored in _stored(json_path)
    }
    site = load_site(json_path, relocated=relocated)
    new = [line_key(ln.path, json_path.parent.resolve(), allow_absolute=True) for ln in site.lines]
    assert list(site.stacks) == [new[0]]
    assert site.lines[0].velocity_source.members[0].line_key == new[0]
    assert site.grids[0].velocity_source.members[0].line_key == new[0]
    assert site.cubes["c1"]["lines"] == [new[0], new[1]]
    assert site.slice_sources["G1"]["lines"] == [new[0], new[2]]
    assert site.relocated_keys == {
        **dict(zip(old[:3], new)),
        old[3]: line_key(moved / "mag" / "a.dat", json_path.parent.resolve(), allow_absolute=True),
    }


def test_opening_never_writes_the_site_file(tmp_path):
    json_path = _saved_site(tmp_path)
    before = json_path.read_bytes()
    moved = _move(tmp_path)
    with pytest.raises(MissingFilesError):
        load_site(json_path)
    assert json_path.read_bytes() == before
    relocated = {
        stored: moved / Path(stored).relative_to(tmp_path / "drive" / "Survey")
        for stored in _stored(json_path)
    }
    load_site(json_path, relocated=relocated)
    assert json_path.read_bytes() == before


def test_a_plain_open_relocates_nothing(tmp_path):
    json_path = _saved_site(tmp_path)
    assert load_site(json_path).relocated_keys == {}


def test_missing_file_is_a_value(tmp_path):
    a = MissingFile("line", "/x/L0.DZT", Path("/x/L0.DZT"), "line 0")
    assert a == MissingFile("line", "/x/L0.DZT", Path("/x/L0.DZT"), "line 0")
