"""The Qt-free magnetometer map cache and mosaic behind the Mag panel."""

from __future__ import annotations

import dataclasses
import json
import os

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.mag import MagFile, MagReadings, MagSetup
from nsgeo_qgis.mag_engine import (
    DEFAULT_MAG_FINISH,
    MAG_STRETCH_PERCENTILE,
    MagEngine,
    MagSettings,
)
from plugin_testing import synthetic_grad601


def _grid(grid_id="M1", origin=(100.0, 100.0), crs="EPSG:32616"):
    return Grid(grid_id, origin, 0.0, 4.0, 4.0, crs, 0.5, instrument="mag")


def _file(tmp_path, grid_id="M1", name="m1.dat", value=5.0):
    path = synthetic_grad601(tmp_path, name, value=value)
    return MagFile.open(path, grid_id, MagSetup())


def test_a_grid_map_is_computed_once_per_settings(tmp_path):
    engine = MagEngine()
    mag, grid = _file(tmp_path), _grid()
    settings = MagSettings()
    _, first = engine.grid_map(mag, grid, settings)
    _, again = engine.grid_map(mag, grid, settings)
    assert again is first
    _, finer = engine.grid_map(mag, grid, dataclasses.replace(settings, cell=0.25))
    assert finer is not first
    assert finer.shape != first.shape


def test_a_replaced_file_is_mapped_afresh(tmp_path):
    engine = MagEngine()
    mag, grid = _file(tmp_path), _grid()
    _, first = engine.grid_map(mag, grid, MagSettings())
    synthetic_grad601(tmp_path, "m1.dat", value=9.0)
    stat = os.stat(mag.path)
    os.utime(mag.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    _, second = engine.grid_map(mag, grid, MagSettings())
    assert second is not first


def test_a_moved_grid_is_mapped_afresh(tmp_path):
    engine = MagEngine()
    mag = _file(tmp_path)
    frame_a, a = engine.grid_map(mag, _grid(), MagSettings())
    frame_b, b = engine.grid_map(mag, _grid(origin=(110.0, 100.0)), MagSettings())
    assert b is not a
    assert frame_b.origin != frame_a.origin


def test_a_grid_in_another_crs_is_left_out(tmp_path):
    engine = MagEngine()
    items = [
        (_file(tmp_path, "M1", "a.dat"), _grid("M1"), ""),
        (_file(tmp_path, "M2", "b.dat"), _grid("M2", (104.0, 100.0), crs="EPSG:32617"), ""),
    ]
    result = engine.mosaic(items, MagSettings())
    assert result is not None
    assert result.grids == ("M1",)
    assert result.left_out == ("M2",)
    assert result.lattice.crs == "EPSG:32616"


def test_no_items_is_no_mosaic():
    assert MagEngine().mosaic([], MagSettings()) is None


def test_the_limit_is_the_95th_percentile_about_the_median(tmp_path):
    engine = MagEngine()
    result = engine.mosaic([(_file(tmp_path), _grid(), "")], MagSettings())
    assert result is not None
    finite = result.array[np.isfinite(result.array)].astype(float)
    centre = float(np.median(finite))
    assert result.centre() == pytest.approx(centre)
    assert MAG_STRETCH_PERCENTILE == 95.0
    assert result.limit() == pytest.approx(np.percentile(np.abs(finite - centre), 95.0), rel=0.05)


def test_the_default_finish_is_kriging_at_three_quarters_of_the_traverse_spacing():
    assert DEFAULT_MAG_FINISH.method == "kriging"
    assert DEFAULT_MAG_FINISH.max_distance_spacings == 0.75
    assert MagSettings().cell == 0.125


def test_the_finish_reaches_by_the_files_traverse_spacing_not_the_grids(tmp_path):
    engine = MagEngine()
    mag, grid = _file(tmp_path), _grid()
    # The grid says 0.5 m; a file walked 1 m apart must reach twice as far.
    wide = MagFile.open(mag.path, "M1", dataclasses.replace(MagSetup(), spacing_m=1.0))
    near = engine.grid_map(mag, grid, MagSettings())[1]
    far = engine.grid_map(wide, grid, MagSettings())[1]
    assert np.isfinite(far).sum() >= np.isfinite(near).sum()


def test_the_cache_is_bounded_and_clearable(tmp_path):
    engine = MagEngine(max_entries=2)
    mag, grid = _file(tmp_path), _grid()
    first = engine.grid_map(mag, grid, MagSettings(cell=0.5))[1]
    engine.grid_map(mag, grid, MagSettings(cell=0.25))
    engine.grid_map(mag, grid, MagSettings(cell=0.2))
    assert engine.grid_map(mag, grid, MagSettings(cell=0.5))[1] is not first
    again = engine.grid_map(mag, grid, MagSettings(cell=0.5))[1]
    engine.clear()
    assert engine.grid_map(mag, grid, MagSettings(cell=0.5))[1] is not again


def test_mosaic_takes_export_limits(tmp_path):
    engine = MagEngine()
    items = [(_file(tmp_path), _grid(), "")]
    settings = MagSettings()
    default = engine.mosaic(items, settings)
    roomy = engine.mosaic(items, settings, max_pixels=100_000_000, max_covered=100_000_000)
    assert roomy.lattice.pixel == settings.cell
    np.testing.assert_array_equal(roomy.array, default.array)
    # A cap the cell cannot meet coarsens the lattice, as the defaults would.
    tight = engine.mosaic(items, settings, max_pixels=100, max_covered=100)
    assert tight.lattice.pixel > settings.cell
    from nsgeo_qgis.mag_engine import MAG_EXPORT_MAX_PIXELS

    assert MAG_EXPORT_MAX_PIXELS == 100_000_000


def test_the_steps_and_the_difference_are_part_of_the_cache_key(tmp_path):
    engine = MagEngine()
    mag, grid = _file(tmp_path), _grid()
    steps = json.dumps([{"step": "mag_zero", "params": {}, "enabled": True}], sort_keys=True)
    raw = engine.grid_map(mag, grid, MagSettings())[1]
    zeroed = engine.grid_map(mag, grid, MagSettings(), steps)[1]
    assert zeroed is not raw
    assert engine.grid_map(mag, grid, MagSettings(), steps)[1] is zeroed
    assert np.nanmedian(zeroed) == pytest.approx(0.0, abs=0.2)
    assert np.nanmedian(raw) > 5.0
    diff = engine.grid_map(mag, grid, MagSettings(), steps, 0)[1]
    assert diff is not zeroed
    np.testing.assert_allclose(
        np.nanmedian(diff), np.nanmedian(raw) - np.nanmedian(zeroed), atol=0.2
    )
    # Nothing the engine cached was written into.
    assert np.nanmedian(raw) > 5.0
    assert engine.grid_map(mag, grid, MagSettings())[1] is raw


def test_an_empty_stack_draws_the_raw_readings(tmp_path):
    engine = MagEngine()
    mag, grid = _file(tmp_path), _grid()
    np.testing.assert_array_equal(
        engine.grid_map(mag, grid, MagSettings(), "[]")[1],
        engine.grid_map(mag, grid, MagSettings())[1],
    )


@pytest.mark.parametrize("steps", ["", json.dumps([{"step": "mag_zero", "params": {}}])])
def test_a_file_reshaped_on_disk_says_why_it_cannot_be_drawn(tmp_path, steps):
    """A `.dat` edited on disk is read afresh; one now holding another number of
    traverses or readings is refused with a reason, never drawn half (#306)."""
    engine = MagEngine()
    mag, grid = _file(tmp_path), _grid()
    engine.grid_map(mag, grid, MagSettings(), steps)
    synthetic_grad601(tmp_path, "m1.dat", rows=9)
    stat = os.stat(mag.path)
    os.utime(mag.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    with pytest.raises(ValueError, match=r"m1\.dat has changed on disk: it now holds 9 traverses"):
        engine.grid_map(mag, grid, MagSettings(), steps)


def _refusing_destripe(monkeypatch):
    """Destripe refuses every input: M19b's steps never refuse in practice (#272)."""
    from nsgeo.mag import Destripe

    def refuse(self, rec):
        raise ValueError("no good")

    monkeypatch.setattr(Destripe, "apply", refuse)


ZERO = json.dumps([{"step": "mag_zero", "params": {}, "enabled": True}], sort_keys=True)
REFUSES = json.dumps(
    [
        {"step": "mag_zero", "params": {}, "enabled": True},
        {"step": "mag_destripe", "params": {"by": "groups"}, "enabled": True},
    ],
    sort_keys=True,
)


def test_a_refusing_grid_is_left_out_and_named(tmp_path, monkeypatch):
    """#306 item 3: the rest of the site still draws."""
    _refusing_destripe(monkeypatch)
    engine = MagEngine()
    m1 = (_file(tmp_path), _grid(), ZERO)
    m2 = (_file(tmp_path, "M2", "m2.dat"), _grid("M2", origin=(104.0, 100.0)), REFUSES)
    shown = engine.mosaic([m1, m2], MagSettings())
    assert shown.grids == ("M1",)
    assert [grid_id for grid_id, _ in shown.refused] == ["M2"]
    assert shown.refused[0][1].title == "Destripe"
    assert str(shown.refused[0][1]) == "no good"
    alone = MagEngine().mosaic([m1], MagSettings())
    np.testing.assert_array_equal(shown.array, alone.array)


def test_every_grid_refusing_raises_the_first_refusal(tmp_path, monkeypatch):
    from nsgeo.processing import StepRefused

    _refusing_destripe(monkeypatch)
    engine = MagEngine()
    m1 = (_file(tmp_path), _grid(), REFUSES)
    with pytest.raises(StepRefused, match="no good"):
        engine.mosaic([m1], MagSettings())


ALL_THREE = json.dumps(
    [
        {"step": "mag_zero", "params": {}, "enabled": True},
        {"step": "mag_destripe", "params": {"by": "groups"}, "enabled": True},
        {"step": "mag_despike", "params": {"window_m": 0.625, "threshold": 6.0}, "enabled": True},
    ],
    sort_keys=True,
)


def _counting_zero(monkeypatch):
    """Count how often Zero the grid runs."""
    from nsgeo.mag import ZeroGrid

    runs = []
    real = ZeroGrid.apply

    def counted(self, rec):
        runs.append(1)
        return real(self, rec)

    monkeypatch.setattr(ZeroGrid, "apply", counted)
    return runs


def _gappy_file(tmp_path, name="m1.dat", grid_id="M1"):
    path = synthetic_grad601(tmp_path, name, missing=((1, 3, 6), (4, 0, 32)))
    return MagFile.open(path, grid_id, MagSetup())


@pytest.mark.parametrize("difference", [None, 1])
def test_cleaned_readings_equal_an_uncached_run(tmp_path, difference):
    """#306 item 4: the cache changes when the steps run, never what they give."""
    from nsgeo.mag import grid_map
    from nsgeo.processing import StepStack

    mag, grid, settings = _gappy_file(tmp_path), _grid(), MagSettings()
    engine = MagEngine()
    engine.grid_map(mag, grid, settings, ALL_THREE, difference)
    cached = engine.grid_map(
        mag, dataclasses.replace(grid, origin=(101.0, 100.0)), settings, ALL_THREE, difference
    )[1]
    fresh = MagEngine().grid_map(
        mag, dataclasses.replace(grid, origin=(101.0, 100.0)), settings, ALL_THREE, difference
    )[1]
    np.testing.assert_array_equal(cached, fresh)
    stack = StepStack.from_dicts(json.loads(ALL_THREE))
    stack.source = MagReadings(mag.readings(), mag.setup)
    shown = stack.result() if difference is None else stack.difference(difference)
    by_hand = grid_map(
        mag,
        dataclasses.replace(grid, origin=(101.0, 100.0)),
        settings.cell,
        settings.finish.in_metres(mag.setup.spacing_m),
        shown.data,
    )[1]
    np.testing.assert_array_equal(cached, by_hand)


def test_nan_stays_where_the_file_has_it(tmp_path):
    mag = _gappy_file(tmp_path)
    cleaned = MagEngine().cleaned(mag, ALL_THREE, None)
    np.testing.assert_array_equal(np.isnan(cleaned), np.isnan(mag.readings()))
    assert not cleaned.flags.writeable


def test_a_cell_change_a_moved_grid_or_a_traverse_correction_does_not_rerun_the_steps(
    tmp_path, monkeypatch
):
    runs = _counting_zero(monkeypatch)
    engine = MagEngine()
    mag, grid = _file(tmp_path), _grid()
    engine.grid_map(mag, grid, MagSettings(), ZERO)
    assert runs == [1]
    engine.grid_map(mag, grid, MagSettings(cell=0.25), ZERO)
    engine.grid_map(
        mag,
        grid,
        dataclasses.replace(MagSettings(), finish=DEFAULT_MAG_FINISH.updated({"method": "idw"})),
        ZERO,
    )
    engine.grid_map(mag, _grid(origin=(110.0, 100.0)), MagSettings(), ZERO)
    stretched = dataclasses.replace(mag, scales=(1.1,) * mag.n_rows)
    engine.grid_map(stretched, grid, MagSettings(), ZERO)
    assert runs == [1]


def test_a_step_file_or_setup_change_reruns_the_steps(tmp_path, monkeypatch):
    runs = _counting_zero(monkeypatch)
    engine = MagEngine()
    mag = _file(tmp_path)
    first = engine.cleaned(mag, ZERO, None)
    assert len(runs) == 1
    # Another set of steps (Zero the grid twice).
    twice = json.dumps(json.loads(ZERO) * 2, sort_keys=True)
    engine.cleaned(mag, twice, None)
    assert len(runs) == 3
    # The file rewritten on disk.
    synthetic_grad601(tmp_path, "m1.dat", value=9.0)
    stat = os.stat(mag.path)
    os.utime(mag.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    rewritten = engine.cleaned(mag, ZERO, None)
    assert len(runs) == 4
    assert rewritten is not first
    # Another setup: a single zero reading now counts as missing.
    other = dataclasses.replace(mag, setup=dataclasses.replace(mag.setup, missing_run=1))
    engine.cleaned(other, ZERO, None)
    assert len(runs) == 5
    # Nothing changed: no run.
    assert engine.cleaned(other, ZERO, None) is engine.cleaned(other, ZERO, None)
    assert len(runs) == 5


def test_a_refusal_is_remembered_and_holds_no_frames(tmp_path, monkeypatch):
    """A refusing grid's steps are not run again on each redraw, and the map
    keeps the refusal's words, not its traceback (and the arrays it holds)."""
    from nsgeo.mag import Destripe
    from nsgeo.processing import StepRefused

    runs = []

    def refuse(self, rec):
        runs.append(1)
        raise ValueError("no good")

    monkeypatch.setattr(Destripe, "apply", refuse)
    engine = MagEngine()
    m1 = (_file(tmp_path), _grid(), ZERO)
    m2 = (_file(tmp_path, "M2", "m2.dat"), _grid("M2", origin=(104.0, 100.0)), REFUSES)
    shown = engine.mosaic([m1, m2], MagSettings())
    engine.mosaic([m1, m2], MagSettings(cell=0.25))
    assert runs == [1]
    assert shown.refused[0][1].__traceback__ is None
    for _ in range(2):
        with pytest.raises(StepRefused, match="no good") as caught:
            engine.cleaned(m2[0], REFUSES, None)
        assert caught.value.title == "Destripe" and caught.value.index == 1
    assert runs == [1]


def _m1_m2(tmp_path):
    m1 = (_file(tmp_path), _grid(), ZERO)
    m2 = (_file(tmp_path, "M2", "m2.dat"), _grid("M2", origin=(104.0, 100.0)), ZERO)
    return m1, m2


@pytest.mark.parametrize("how", ["deleted", "reshaped", "garbled"])
def test_a_grid_whose_file_cannot_be_read_is_left_out_and_named(tmp_path, how):
    """The owner's answer on #306: like a refusing grid, a grid whose file is gone,
    reshaped on disk or no longer a Grad601 file is left out of Whole site and named."""
    engine = MagEngine()
    m1, m2 = _m1_m2(tmp_path)
    path = m2[0].path
    if how == "deleted":
        path.unlink()
    elif how == "reshaped":
        synthetic_grad601(tmp_path, "m2.dat", rows=9)
    else:
        path.write_text("this is not a Grad601 file\n")
    if path.exists():
        stat = os.stat(path)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    shown = engine.mosaic([m1, m2], MagSettings())
    assert shown.grids == ("M1",)
    assert shown.unreadable == (("M2", "m2.dat"),)
    assert shown.refused == ()
    np.testing.assert_array_equal(shown.array, MagEngine().mosaic([m1], MagSettings()).array)


def test_with_every_file_unreadable_the_first_reason_is_raised(tmp_path):
    engine = MagEngine()
    m1, m2 = _m1_m2(tmp_path)
    m1[0].path.unlink()
    m2[0].path.unlink()
    with pytest.raises(FileNotFoundError):
        engine.mosaic([m1, m2], MagSettings())
