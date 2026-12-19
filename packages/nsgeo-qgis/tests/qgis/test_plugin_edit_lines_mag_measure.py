"""Measure in Edit lines on a magnetometer grid (M19b Plan B).

The grid `M1` is 12 x 20 m, axis y: 24 traverses of 160 readings, whose readings come from
one field of blobs staggered -0.25 m along each traverse's travel, so Measure should find
-0.25. Tests of the dialog's handling of a run in flight replace `measure_mag` in
`nsgeo_qgis.destagger_job` with a canned function, as the GPR tests do; the rest measure.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import replace

import nsgeo_qgis.destagger_job as job_module
import numpy as np
import pytest
from nsgeo.destagger import AxisResult, DestaggerResult, LineResult, LineStatus, MeasureStopped
from nsgeo.geometry.grid import Grid
from nsgeo.mag import MagFile, MagSetup
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.edit_lines_dialog import (
    COL_DESTAGGER,
    COL_SCALE,
    MAG_FILE_REPLACED,
    MAG_MEASURE_NO_TARGETS,
    MAG_MEASURE_TIP,
    MEASURE_DISCARDED,
    MEASURE_STOPPED,
    EditLinesDialog,
)
from plugin_testing import spin_until, staggered_grad601
from tests.real_data import MAG_FILES

CRS = "EPSG:32616"
M1 = Grid("M1", (100.0, 100.0), 0.0, 12.0, 20.0, CRS, 0.5, instrument="mag")
STAGGER = -0.25
N_ROWS = 24
N_READINGS = 160

_rng = np.random.default_rng(3)
_CENTRES = _rng.uniform([0.0, 0.0], [12.0, 20.0], (40, 2))
_SIGMA = _rng.uniform(0.3, 0.8, 40)
_AMPLITUDE = _rng.uniform(5.0, 30.0, 40) * _rng.choice([-1.0, 1.0], 40)


def field(offset, along):
    """40 Gaussian blobs over the grid, 5 to 30 nT either sign."""
    d2 = (offset - _CENTRES[:, 0]) ** 2 + (np.asarray(along)[:, None] - _CENTRES[:, 1]) ** 2
    return (_AMPLITUDE * np.exp(-d2 / (2 * _SIGMA**2))).sum(axis=1)


def _open(root, setup=None, path=None):
    setup = setup or MagSetup(axis="y")
    root.mkdir(parents=True, exist_ok=True)
    session = SiteSession()
    session.new_site(root)
    session.add_grid(M1)
    if path is None:
        path = staggered_grad601(root / "raw" / "mag", "m1.dat", M1, setup, STAGGER, field)
    session.mag.set_mag_file(MagFile.open(path, "M1", setup))
    session.save()
    return session


class Canned:
    """A stand-in for `measure_mag`: records what it was given, can block on an event."""

    def __init__(self, gate=False):
        self.gate = threading.Event() if gate else None
        self.seen: list = []
        self.result: DestaggerResult | None = None

    def release(self):
        if self.gate is not None:
            self.gate.set()

    def __call__(self, lines, should_stop):
        self.seen.append(list(lines))
        if self.gate is not None:
            assert self.gate.wait(30), "the test never released the measure"
        if should_stop():
            raise MeasureStopped()
        results = {ln.key: LineResult(ln.key, ln.ruled.axis, LineStatus.GRID, -0.2) for ln in lines}
        self.result = DestaggerResult({("y", "tape"): AxisResult("y", -0.2, 0.01, 24)}, results)
        return self.result


@pytest.fixture
def make(qgis_app, tmp_path, monkeypatch):
    made: list = []

    def _make(canned=None, setup=None, path=None):
        session = _open(tmp_path / f"site{len(made)}", setup, path)
        if canned is not None:
            monkeypatch.setattr(job_module, "measure_mag", canned)
        dialog = EditLinesDialog(session, "M1")
        made.append((dialog, canned))
        return session, dialog

    yield _make
    for dialog, canned in made:
        if canned is not None:
            canned.release()
        dialog._measurer.shutdown()
        dialog.hide()
        dialog.deleteLater()


def _finish(dialog):
    assert spin_until(lambda: not dialog._measurer.busy)


def _shift(dialog, row):
    return dialog.edit_for(dialog.keys()[row]).travel_shift


def _measure_rows(dialog, rows):
    dialog.select_keys([dialog.keys()[r] for r in rows])
    dialog.measure()
    _finish(dialog)


def test_measure_shows_on_a_mag_grid(make):
    session, dialog = make()
    assert dialog.measure_button.isVisibleTo(dialog)
    assert dialog.measure_button.toolTip() == MAG_MEASURE_TIP


def test_measure_fills_the_selected_traverses_and_leaves_the_box_to_them(make):
    """The Destagger box shows the selected traverses' values; Measure no longer writes the
    grid's value into it (#299). The status line gives the grid's value."""
    session, dialog = make()
    assert len(dialog.keys()) == N_ROWS
    _measure_rows(dialog, range(4))
    filled = {round(_shift(dialog, r), 3) for r in range(4)}
    if len(filled) == 1:
        assert dialog.destagger_box.text() == f"{filled.pop():.3f}"
    else:
        assert (
            dialog.destagger_box.text() == ""
            and "(mixed)" in dialog.destagger_box.placeholderText()
        )
    assert all(_shift(dialog, r) == pytest.approx(STAGGER, abs=0.05) for r in range(4))
    assert all(_shift(dialog, r) is None for r in range(4, N_ROWS))
    text = dialog.status.text()
    assert text.startswith("Measured -0.2") and "from 24 traverses" in text, text
    assert dialog.measure_button.text() == "Measure"


def test_ok_writes_the_measured_destagger_to_the_file(make):
    session, dialog = make()
    _measure_rows(dialog, range(4))
    values = [_shift(dialog, r) for r in range(4)]
    dialog.accept()
    mag = session.mag.mag_file_on("M1")
    assert list(mag.shifts[:4]) == pytest.approx(values)
    assert all(s == 0.0 for s in mag.shifts[4:])


def test_measure_reads_the_pending_scale_not_the_destagger(make):  # Review Focus 4
    canned = Canned()
    session, dialog = make(canned)
    dialog.table.item(0, COL_SCALE).setText("1.05")
    dialog.table.item(0, COL_DESTAGGER).setText("0.4")
    _measure_rows(dialog, [0])
    (lines,) = canned.seen
    mag = session.mag.mag_file_on("M1")
    placement = mag.traverses(M1)[0].placement
    expected = replace(placement, scale=1.05, travel_shift=0.0).along(N_READINGS, 8.0)
    assert np.allclose(lines[0].ruled.distance, expected)
    assert len(lines) == N_ROWS  # every traverse is compared, whatever is selected


def test_measure_is_given_the_raw_readings_not_the_cleaned_ones(make):  # final review
    """Measure compares each traverse's own readings in walked order, whatever the grid's
    steps (Zero the grid, Destripe, Despike) do to the map: not one cleaned reading."""
    canned = Canned()
    session, dialog = make(canned)
    for i in range(len(session.mag.mag_steps("M1"))):
        session.mag.set_mag_step_enabled("M1", i, True)
    mag = session.mag.mag_file_on("M1")
    raw = mag.readings()
    cleaned = session.mag.mag_stack_for("M1").result().data
    assert not np.allclose(cleaned, raw, equal_nan=True)  # the steps do change the map
    _measure_rows(dialog, range(4))
    (lines,) = canned.seen
    given = {ln.key: ln.readings for ln in lines}
    traverses = mag.traverses(session.grid("M1"))
    assert sorted(given) == sorted(dialog.keys())
    for key, t in zip(dialog.keys(), traverses):
        assert np.array_equal(given[key], t.walked(raw[t.row]), equal_nan=True), key


def test_a_one_way_mag_grid_says_there_is_nothing_to_measure(make):
    session, dialog = make(setup=MagSetup(axis="y", zigzag=False))
    _measure_rows(dialog, range(4))
    assert "every line was walked the same way" in dialog.status.text()
    assert dialog.status.text().endswith("Nothing was changed.")
    assert all(_shift(dialog, r) is None for r in range(N_ROWS))


def test_stop_changes_nothing(make):
    canned = Canned(gate=True)
    session, dialog = make(canned)
    dialog.select_keys(dialog.keys())
    dialog.measure()
    assert dialog.measure_button.text() == "Stop"
    assert spin_until(lambda: bool(canned.seen))  # the worker is inside the measure
    dialog.measure()
    assert dialog.measure_button.text() == "Measure"
    assert dialog.status.text() == MEASURE_STOPPED
    canned.release()
    spin_until(lambda: False, 300)  # let any wrongly queued result land
    assert [_shift(dialog, r) for r in range(N_ROWS)] == [None] * N_ROWS
    assert dialog.status.text() == MEASURE_STOPPED
    assert dialog.destagger_box.text() == "0.000"


def test_an_edit_while_measuring_discards_the_results(make):  # Review Focus 5
    canned = Canned(gate=True)
    session, dialog = make(canned)
    dialog.select_keys(dialog.keys())
    dialog.measure()
    assert spin_until(lambda: bool(canned.seen))
    dialog.table.item(2, COL_SCALE).setText("1.02")
    canned.release()
    _finish(dialog)
    assert [_shift(dialog, r) for r in range(N_ROWS)] == [None] * N_ROWS
    assert dialog.status.text() == MEASURE_DISCARDED


def test_a_replaced_file_is_not_measured(make, tmp_path):  # Review Focus 3
    canned = Canned()
    session, dialog = make(canned)
    other = staggered_grad601(tmp_path / "other", "m1b.dat", M1, MagSetup(axis="y"), 0.1, field)
    session.mag.set_mag_file(MagFile.open(other, "M1", MagSetup(axis="y")))
    dialog.select_keys(dialog.keys()[:4])
    dialog.measure()
    assert not dialog._measurer.busy
    assert canned.seen == []
    assert dialog.status.text() == MAG_FILE_REPLACED
    assert [_shift(dialog, r) for r in range(N_ROWS)] == [None] * N_ROWS


def test_a_setup_changed_while_open_is_not_measured(make):  # Review Focus 3, final review
    """The table's placements are the old setup's: Measure must not mix them with the
    new setup's walked order."""
    canned = Canned()
    session, dialog = make(canned)
    session.mag.change_mag_setup("M1", MagSetup(axis="y", zigzag=False))
    dialog.select_keys(dialog.keys()[:4])
    dialog.measure()
    assert not dialog._measurer.busy
    assert canned.seen == []
    assert dialog.status.text() == MAG_FILE_REPLACED
    assert [_shift(dialog, r) for r in range(N_ROWS)] == [None] * N_ROWS


def test_a_missing_file_is_reported_and_changes_nothing(make):  # Review Focus 3
    session, dialog = make()
    session.mag.mag_file_on("M1").path.unlink()
    _measure_rows(dialog, range(4))
    text = dialog.status.text()
    assert text.startswith("Could not measure:") and text.endswith("Nothing was changed."), text
    assert [_shift(dialog, r) for r in range(N_ROWS)] == [None] * N_ROWS


def test_measure_with_nothing_selected_says_what_to_do(make):
    session, dialog = make()
    dialog.table.clearSelection()
    dialog.measure()
    assert dialog.status.text() == MAG_MEASURE_NO_TARGETS
    assert not dialog._measurer.busy


@pytest.mark.skipif(not MAG_FILES, reason="no real mag files under tests/data/local")
def test_measure_on_a_real_mag_grid(qgis_app, tmp_path):
    (path,) = [p for p in MAG_FILES if p.name == "example1.dat"]
    session = SiteSession()
    session.new_site(tmp_path)
    session.add_grid(Grid("M1", (100.0, 100.0), 0.0, 30.0, 30.0, CRS, 0.5, instrument="mag"))
    session.mag.set_mag_file(MagFile.open(path, "M1", MagSetup()))
    dialog = EditLinesDialog(session, "M1")
    try:
        started = time.monotonic()
        _measure_rows(dialog, range(len(dialog.keys())))
        found = re.search(r"Measured ([+-]\d+\.\d+) m from 60 traverses", dialog.status.text())
        assert found, dialog.status.text()
        assert float(found.group(1)) == pytest.approx(-0.25, abs=0.03)
        assert time.monotonic() - started < 20
    finally:
        dialog._measurer.shutdown()
        dialog.deleteLater()
