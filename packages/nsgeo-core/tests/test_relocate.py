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
from nsgeo.model.trim import Trim
from nsgeo.processing import StepStack, build_step
from nsgeo.project import (
    MissingFile,
    MissingFilesError,
    ProjectError,
    line_key,
    load_site,
    save_site,
)
from nsgeo.relocate import Relocator, folder_move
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
    lines[1] = dataclasses.replace(lines[1], trims=(Trim(50, 55),))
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
    return [e["path"] for e in doc["lines"]] + [e["path"] for e in doc.get("mag_files", [])]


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


# ---- folder_move --------------------------------------------------------------


def test_folder_move_takes_the_shared_tail_as_unchanged():
    old = Path("/media/drive/Survey/GRID1/L0.DZT")
    assert folder_move(old, Path("/data/Survey/GRID1/L0.DZT")) == (
        Path("/media/drive"),
        Path("/data"),
    )


def test_folder_move_follows_a_renamed_folder():
    old = Path("/media/drive/Survey/GRID1/L0.DZT")
    assert folder_move(old, Path("/data/Copy/GRID1/L0.DZT")) == (
        Path("/media/drive/Survey"),
        Path("/data/Copy"),
    )


def test_folder_move_needs_the_same_file_name():
    assert folder_move(Path("/media/drive/L0.DZT"), Path("/data/L0 copy.DZT")) is None


def test_folder_move_never_consumes_a_whole_path():
    assert folder_move(Path("/Survey/L0.DZT"), Path("/data/Survey/L0.DZT")) == (
        Path("/"),
        Path("/data"),
    )


# ---- Relocator ---------------------------------------------------------------


def test_pointing_at_one_file_finds_the_rest_of_its_folder(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    r = Relocator(json_path)
    assert len(r.still_missing) == 4
    outcome = r.point(r.missing[1].stored, moved / "GRID1" / "L1.DZT")
    assert sorted(outcome.found) == sorted(_stored(json_path))
    assert outcome.refused == {}
    assert r.still_missing == []
    assert r.found[r.missing[3].stored] == moved / "mag" / "a.dat"


def test_one_pick_moves_only_its_own_old_folder(tmp_path):
    json_path = _saved_site(tmp_path)
    # The mag file was on a second drive.
    share = tmp_path / "share" / "Mag"
    share.mkdir(parents=True)
    shutil.move(str(tmp_path / "drive" / "Survey" / "mag" / "a.dat"), str(share / "a.dat"))
    doc = json.loads(json_path.read_text())
    doc["mag_files"][0]["path"] = (share / "a.dat").as_posix()
    json_path.write_text(json.dumps(doc))
    moved = _move(tmp_path)
    shutil.move(str(share), str(tmp_path / "local" / "Mag"))
    r = Relocator(json_path)
    assert [str(folder) for folder, _ in r.groups()] == [
        str(tmp_path / "drive" / "Survey" / "GRID1"),
        str(share),
    ]
    r.point(r.missing[0].stored, moved / "GRID1" / "L0.DZT")
    assert [m.kind for m in r.still_missing] == ["mag"]
    r.point(r.missing[3].stored, tmp_path / "local" / "Mag" / "a.dat")
    assert r.still_missing == []


def test_a_pick_with_another_name_moves_only_that_file(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    shutil.copy(moved / "GRID1" / "L0.DZT", moved / "L0 copy.DZT")
    r = Relocator(json_path)
    outcome = r.point(r.missing[0].stored, moved / "L0 copy.DZT")
    assert outcome.found == [r.missing[0].stored]
    assert len(r.still_missing) == 3


def test_search_asks_when_a_name_is_found_twice(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    (tmp_path / "local" / "Backup").mkdir()
    shutil.copy(moved / "GRID1" / "L0.DZT", tmp_path / "local" / "Backup" / "L0.DZT")
    r = Relocator(json_path)
    outcome = r.search(tmp_path / "local")
    l0 = r.missing[0].stored
    assert sorted(outcome.found) == sorted(_stored(json_path)[1:])
    assert {k: sorted(v) for k, v in outcome.ambiguous.items()} == {
        l0: sorted([moved / "GRID1" / "L0.DZT", tmp_path / "local" / "Backup" / "L0.DZT"])
    }
    assert [m.stored for m in r.still_missing] == [l0]
    assert r.choose(l0, tmp_path / "local" / "Backup" / "L0.DZT") is None
    assert r.still_missing == []


def test_search_offers_only_same_data_candidates(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    (tmp_path / "local" / "Other").mkdir()
    (tmp_path / "local" / "Other" / "L0.DZT").write_bytes(b"not radar data")
    r = Relocator(json_path)
    outcome = r.search(tmp_path / "local")
    assert outcome.ambiguous == {}
    assert r.found[r.missing[0].stored] == moved / "GRID1" / "L0.DZT"


def test_search_finds_nothing_in_an_unrelated_folder(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    r = Relocator(json_path)
    outcome = r.search(tmp_path / "elsewhere")
    assert (outcome.found, outcome.refused, outcome.ambiguous) == ([], {}, {})
    assert len(r.still_missing) == 4


def test_a_same_named_radar_file_that_is_not_radar_data_is_refused(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    fake = tmp_path / "fake" / "GRID1" / "L0.DZT"
    fake.parent.mkdir(parents=True)
    fake.write_bytes(b"not radar data")
    r = Relocator(json_path)
    outcome = r.point(r.missing[0].stored, fake)
    assert outcome.found == []
    assert r.refused[r.missing[0].stored].startswith("cannot be read")
    assert len(r.still_missing) == 4


def test_a_same_named_radar_file_too_short_for_the_site_is_refused(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    short = _write_line(tmp_path / "other" / "GRID1" / "L1.DZT", n_traces=40)
    r = Relocator(json_path)
    reason = r.choose(r.missing[1].stored, short)
    assert reason == "has 40 traces of 512 samples, but the site's line had 60 of 512"
    assert r.refused[r.missing[1].stored] == reason


def test_the_counts_are_saved_with_each_line(tmp_path):
    doc = json.loads(_saved_site(tmp_path).read_text())
    assert [(e["n_traces"], e["n_samples"]) for e in doc["lines"]] == [(N_TRACES, 512)] * 3


def test_a_same_named_radar_file_with_another_trace_count_is_refused(tmp_path):
    # Walkthrough R4 (2026-12-14): line 2 has no trims, fits or GPS, so it
    # refers to no trace, and before the counts any readable DZT of its name
    # was taken -- GSSI's FILE__003.DZT from another project, say.
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    other = _write_line(tmp_path / "other" / "GRID1" / "L2.DZT", n_traces=N_TRACES + 5)
    r = Relocator(json_path)
    reason = r.choose(r.missing[2].stored, other)
    assert reason == "has 65 traces of 512 samples, but the site's line had 60 of 512"
    assert r.refused[r.missing[2].stored] == reason
    assert r.missing[2].stored not in r.found


def test_a_same_named_radar_file_with_other_samples_per_trace_is_refused(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    other = tmp_path / "other" / "GRID1" / "L2.DZT"
    other.parent.mkdir(parents=True)
    write_dzt(other, np.zeros((256, N_TRACES), dtype=np.int32))
    r = Relocator(json_path)
    reason = r.choose(r.missing[2].stored, other)
    assert reason == "has 60 traces of 256 samples, but the site's line had 60 of 512"


def test_pointing_at_a_wrong_line_finds_nothing_else(tmp_path):
    # A wrong file is refused before its folder is taken as the move, so the
    # rest of that folder does not come with it.
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    for i in range(3):
        _write_line(tmp_path / "other" / "GRID1" / f"L{i}.DZT", n_traces=N_TRACES + 1)
    r = Relocator(json_path)
    outcome = r.point(r.missing[2].stored, tmp_path / "other" / "GRID1" / "L2.DZT")
    assert outcome.found == []
    assert len(r.still_missing) == 4


def test_search_skips_a_same_named_radar_file_with_another_trace_count(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    _write_line(tmp_path / "local" / "Other" / "L2.DZT", n_traces=N_TRACES + 1)
    r = Relocator(json_path)
    outcome = r.search(tmp_path / "local")
    assert outcome.ambiguous == {}
    assert r.found[r.missing[2].stored] == moved / "GRID1" / "L2.DZT"


def test_a_site_saved_before_the_line_counts_checks_the_traces_it_refers_to(tmp_path):
    json_path = _saved_site(tmp_path)
    doc = json.loads(json_path.read_text())
    for entry in doc["lines"]:
        del entry["n_traces"], entry["n_samples"]
    json_path.write_text(json.dumps(doc))
    _move(tmp_path)
    short = _write_line(tmp_path / "other" / "GRID1" / "L1.DZT", n_traces=40)
    r = Relocator(json_path)
    assert r.choose(r.missing[1].stored, short) == "has 40 traces, but the site refers to trace 56"
    # A line with nothing that names a trace takes any readable file of its
    # name until the site is saved with the counts.
    other = _write_line(tmp_path / "other" / "GRID1" / "L2.DZT", n_traces=N_TRACES + 5)
    assert r.choose(r.missing[2].stored, other) is None


def test_a_radar_file_of_another_format_is_refused(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    other = tmp_path / "other" / "L0.rd3"
    other.parent.mkdir()
    other.write_bytes(b"\0" * 64)
    r = Relocator(json_path)
    reason = r.choose(r.missing[0].stored, other)
    assert reason is not None and "GSSI DZT" in reason


def test_a_same_named_mag_file_of_another_shape_is_refused(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    other = tmp_path / "other" / "mag" / "a.dat"
    other.parent.mkdir(parents=True)
    write_grad601(other, np.ones((4, 12)))
    r = Relocator(json_path)
    reason = r.choose(r.missing[3].stored, other)
    assert reason == "has 4 traverses of 12 readings, but the site's file had 4 of 16"


def test_a_site_saved_before_the_counts_checks_the_corrected_traverses(tmp_path):
    json_path = _saved_site(tmp_path)
    doc = json.loads(json_path.read_text())
    for key in ("n_traverses", "n_readings"):
        del doc["mag_files"][0][key]
    json_path.write_text(json.dumps(doc))
    _move(tmp_path)
    other = tmp_path / "other" / "mag" / "a.dat"
    other.parent.mkdir(parents=True)
    write_grad601(other, np.ones((2, 16)))
    r = Relocator(json_path)
    reason = r.choose(r.missing[3].stored, other)
    assert reason == "has 2 traverses, but the site corrects traverse 4"
    # Any shape that holds the corrected traverses is taken.
    write_grad601(other, np.ones((5, 12)))
    assert r.choose(r.missing[3].stored, other) is None


def test_the_counts_are_saved_with_each_mag_file(tmp_path):
    doc = json.loads(_saved_site(tmp_path).read_text())
    assert (doc["mag_files"][0]["n_traverses"], doc["mag_files"][0]["n_readings"]) == (4, 16)


def test_a_same_named_mag_file_that_is_not_grad601_is_refused(tmp_path):
    json_path = _saved_site(tmp_path)
    _move(tmp_path)
    other = tmp_path / "other" / "mag" / "a.dat"
    other.parent.mkdir(parents=True)
    other.write_text("hello, world\n")
    r = Relocator(json_path)
    reason = r.choose(r.missing[3].stored, other)
    assert reason is not None and reason.startswith("is not a Grad601 grid file")


def test_a_folder_is_not_a_file(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    r = Relocator(json_path)
    assert r.choose(r.missing[0].stored, moved) == "is not a file"


def test_pointing_at_the_original_place_once_the_drive_is_back(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path)
    r = Relocator(json_path)
    shutil.move(str(moved), str(tmp_path / "drive" / "Survey"))
    r.point(r.missing[0].stored, r.missing[0].expected)
    assert r.still_missing == []
    # Nothing really moved, so no key changes and nothing is left to save.
    assert load_site(json_path, relocated=r.found).relocated_keys == {}


def test_a_relative_path_inside_the_site_folder_relocates_too(tmp_path):
    site_dir = tmp_path / "site"
    line = Line.open(
        _write_line(site_dir / "data" / "L0.DZT"), GridPlacement("G1", "y", 0.0, 0.0, 1)
    )
    grid = Grid("G1", (500.0, 700.0), 0.0, 20.0, 20.0, "EPSG:32616", 0.5)
    json_path = site_dir / "survey.nsgeo.json"
    save_site(Site(grids=[grid], lines=[line]), json_path)
    (site_dir / "data").rename(site_dir / "radar")
    r = Relocator(json_path)
    assert r.missing[0].stored == "data/L0.DZT"
    r.point("data/L0.DZT", site_dir / "radar" / "L0.DZT")
    site = load_site(json_path, relocated=r.found)
    assert site.lines[0].path == site_dir.resolve() / "radar" / "L0.DZT"


def test_the_relocator_never_writes_the_site_file(tmp_path):
    json_path = _saved_site(tmp_path)
    before = json_path.read_bytes()
    moved = _move(tmp_path)
    r = Relocator(json_path)
    r.point(r.missing[0].stored, moved / "GRID1" / "L0.DZT")
    r.search(tmp_path / "local")
    assert json_path.read_bytes() == before


def test_the_next_save_records_files_moved_into_the_site_folder_as_relative(tmp_path):
    json_path = _saved_site(tmp_path)
    moved = _move(tmp_path, "site/Survey")
    r = Relocator(json_path)
    r.point(r.missing[0].stored, moved / "GRID1" / "L0.DZT")
    site = load_site(json_path, relocated=r.found)
    save_site(site, json_path)  # no allow_absolute: every file is in the site folder now
    assert _stored(json_path) == [
        "Survey/GRID1/L0.DZT",
        "Survey/GRID1/L1.DZT",
        "Survey/GRID1/L2.DZT",
        "Survey/mag/a.dat",
    ]
    doc = json.loads(json_path.read_text())
    assert doc["lines"][0]["velocity_source"]["members"][0]["line_key"] == "Survey/GRID1/L0.DZT"
    # The site is portable now: move the whole folder and it opens as it is.
    shutil.move(str(tmp_path / "site"), str(tmp_path / "moved-site"))
    again = load_site(tmp_path / "moved-site" / "survey.nsgeo.json")
    assert list(again.stacks) == ["Survey/GRID1/L0.DZT"]
    assert again.lines[1].trims == (Trim(50, 55),)


# ---- repeated file names (GSSI writes FILE____001.DZT in every project folder) ----

GSSI = "FILE____001.DZT"


def _gssi_site(tmp_path: Path, lengths: tuple[int, int] = (60, 70)) -> Path:
    """Two lines with the same file name in `drive/Survey/GRID1` and `GRID2`,
    of different lengths unless `lengths` says otherwise, each with its own
    processing stack."""
    survey = tmp_path / "drive" / "Survey"
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    grid = Grid("G1", (500.0, 700.0), 0.0, 20.0, 20.0, "EPSG:32616", 0.5)
    lines = [
        Line.open(
            _write_line(survey / folder / GSSI, n_traces=n),
            GridPlacement("G1", "y", i * 0.5, 0.0, 1, label=folder),
        )
        for i, (folder, n) in enumerate(zip(("GRID1", "GRID2"), lengths))
    ]
    site = Site(grids=[grid], lines=lines)
    root = site_dir.resolve()
    for i, line in enumerate(lines):
        stack = StepStack()
        stack.append(build_step("dewow", window_ns=4.0 + i))
        site.stacks[line_key(line.path, root, allow_absolute=True)] = stack
    json_path = site_dir / "survey.nsgeo.json"
    save_site(site, json_path, allow_absolute=True)
    return json_path


def test_search_tells_same_named_files_apart_by_their_folders(tmp_path):
    json_path = _gssi_site(tmp_path)
    moved = _move(tmp_path)
    r = Relocator(json_path)
    outcome = r.search(tmp_path / "local")
    assert outcome.ambiguous == {}
    assert r.found == {
        r.missing[0].stored: moved / "GRID1" / GSSI,
        r.missing[1].stored: moved / "GRID2" / GSSI,
    }


def test_search_never_gives_one_file_to_two_missing_files(tmp_path):
    # Lines of one length, so the one file found could be either.
    json_path = _gssi_site(tmp_path, lengths=(60, 60))
    moved = _move(tmp_path)
    flat = tmp_path / "flat"
    flat.mkdir()
    shutil.copy(moved / "GRID1" / GSSI, flat / GSSI)
    r = Relocator(json_path)
    outcome = r.search(flat)
    assert outcome.found == []
    assert set(outcome.ambiguous) == {m.stored for m in r.missing}
    assert r.found == {}


def test_search_offers_a_same_named_file_only_to_the_line_of_its_size(tmp_path):
    json_path = _gssi_site(tmp_path)
    moved = _move(tmp_path)
    flat = tmp_path / "flat"
    flat.mkdir()
    shutil.copy(moved / "GRID1" / GSSI, flat / GSSI)
    r = Relocator(json_path)
    outcome = r.search(flat)
    grid1, grid2 = (m.stored for m in r.missing)
    # Its folder can't say it is GRID1's, so that is asked; GRID2's says why not.
    assert outcome.ambiguous == {grid1: [flat / GSSI]}
    why = "has 60 traces of 512 samples, but the site's line had 70 of 512"
    assert outcome.refused == {grid2: why}
    assert r.found == {}


def test_a_file_already_used_for_one_line_is_refused_for_another(tmp_path):
    json_path = _gssi_site(tmp_path)
    moved = _move(tmp_path)
    r = Relocator(json_path)
    assert r.choose(r.missing[0].stored, moved / "GRID1" / GSSI) is None
    reason = r.choose(r.missing[1].stored, moved / "GRID1" / GSSI)
    assert reason == "is already used for GRID1"
    assert r.missing[1].stored not in r.found


def test_a_file_the_site_already_uses_is_refused(tmp_path):
    json_path = _saved_site(tmp_path)
    survey = tmp_path / "drive" / "Survey"
    (survey / "GRID1" / "L1.DZT").unlink()
    r = Relocator(json_path)
    assert r.choose(r.missing[0].stored, survey / "GRID1" / "L0.DZT") == (
        "is already used for line 0"
    )


def test_load_site_refuses_two_files_relocated_onto_one(tmp_path):
    json_path = _gssi_site(tmp_path)
    moved = _move(tmp_path)
    stored = _stored(json_path)
    with pytest.raises(ProjectError, match="more than one"):
        load_site(json_path, relocated={s: moved / "GRID1" / GSSI for s in stored})
