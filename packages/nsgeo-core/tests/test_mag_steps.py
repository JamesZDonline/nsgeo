"""The mag steps on synthetic readings (the real files are in test_mag_real_files.py)."""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from nsgeo.mag import (
    MAG_STEPS,
    Despike,
    Destripe,
    MagReadings,
    MagSetup,
    ZeroGrid,
    default_mag_stack,
    sensor_direction_groups,
)
from nsgeo.processing import grouped_steps, step_instrument
from nsgeo.processing.base import available_steps, build_step, default_params
from nsgeo.processing.stack import StepStack


def test_zero_the_grid_moves_the_median_to_zero_and_keeps_nan():
    data = 5.0 + np.linspace(0, 1, 40).reshape(4, 10)
    data[1, 2] = np.nan
    data[3, 7] = np.nan
    median = np.nanmedian(data)
    out = ZeroGrid().apply(MagReadings(data, MagSetup()))
    assert abs(np.nanmedian(out.data)) < 1e-12
    np.testing.assert_array_equal(np.isnan(out.data), np.isnan(data))
    assert out.notes == (f"moved {-median:+.2f} nT",)


def test_groups_follow_sensor_and_direction():
    g = sensor_direction_groups(MagSetup(), 8)
    assert len(set(g)) == 4
    np.testing.assert_array_equal(g, np.arange(8) % 4)
    assert len(set(sensor_direction_groups(MagSetup(sensors=1, zigzag=False), 8))) == 1
    np.testing.assert_array_equal(sensor_direction_groups(MagSetup(sensors=1), 8), np.arange(8) % 2)


def _four_group_data(offsets=(3.68, 4.08, 4.24, 2.90), n_rows=8, n=20):
    data = np.zeros((n_rows, n))
    for r in range(n_rows):
        data[r] = offsets[r % 4]
    return data


def test_destripe_groups_sets_each_group_median_to_zero():
    data = _four_group_data()
    out = Destripe().apply(MagReadings(data, MagSetup()))
    for g in range(4):
        assert abs(np.nanmedian(out.data[g::4])) < 1e-9
    assert out.notes == ("4 groups moved -4.24 to -2.90 nT",)


def test_destripe_traverses_zeros_each_row():
    rng = np.random.default_rng(0)
    data = rng.normal(size=(8, 20)) + np.arange(8)[:, None]
    out = Destripe(by="traverses").apply(MagReadings(data, MagSetup()))
    for r in range(8):
        assert abs(np.nanmedian(out.data[r])) < 1e-9
    assert out.notes[0].startswith("8 traverses moved ")


def test_a_group_with_no_readings_is_left_alone():
    data = _four_group_data()
    data[1::4] = np.nan
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = Destripe().apply(MagReadings(data, MagSetup()))
    assert np.isnan(out.data[1::4]).all()
    assert out.notes[0].startswith("3 groups moved ")
    assert out.notes[0].endswith("; 1 left alone (no readings)")
    assert abs(np.nanmedian(out.data[0::4])) < 1e-9


def test_destripe_note_for_one_group_gives_one_value():
    data = np.full((4, 10), 5.0)
    out = Destripe(by="traverses").apply(MagReadings(data[:1], MagSetup()))
    assert out.notes == ("1 traverse moved -5.00 nT",)
    same = Destripe().apply(MagReadings(np.full((4, 10), 2.0), MagSetup(sensors=1, zigzag=False)))
    assert same.notes[0] == "1 group moved -2.00 nT"


def test_destripe_note_with_one_group_moved_and_one_empty():
    data = np.full((2, 10), 3.0)
    data[1] = np.nan
    out = Destripe(by="traverses").apply(MagReadings(data, MagSetup()))
    assert out.notes == ("1 traverse moved -3.00 nT; 1 left alone (no readings)",)


def test_despike_window_is_capped_at_the_traverse(monkeypatch):
    import nsgeo.mag.steps as steps

    rng = np.random.default_rng(1)
    data = rng.normal(size=(60, 240))
    data[5, 7] = 80.0
    rec = MagReadings(data, MagSetup())
    n = data.shape[1]
    widths = []
    real_windows = steps._windows

    def recording_windows(row_padded, n_, w):
        widths.append(w)
        return real_windows(row_padded, n_, w)

    monkeypatch.setattr(steps, "_windows", recording_windows)
    big = Despike(window_m=1000.0).apply(rec)
    assert widths == [2 * n - 1]
    monkeypatch.setattr(steps, "_windows", real_windows)
    rpm = rec.setup.readings_per_metre
    same = Despike(window_m=(2 * n - 1) / rpm).apply(rec)
    assert np.array_equal(big.data, same.data, equal_nan=True)
    with pytest.raises(ValueError):
        build_step("mag_despike", window_m=11.0)


# Spec section 3's clipped peak: a wide anomaly the sensor saturates on.
PEAK = [-20.5, -72.5, -100.0, -92.2, -45.9, -92.2, -100.0, -72.5]


def test_despike_replaces_a_lone_glitch_and_spares_a_wide_peak():
    rng = np.random.default_rng(1)
    data = np.round(0.1 * rng.normal(size=(2, 60)), 2)
    data[0, 30] += 30.0
    data[1, 20 : 20 + len(PEAK)] = PEAK
    before = data.copy()
    out = Despike().apply(MagReadings(data, MagSetup()))
    np.testing.assert_array_equal(data, before)
    assert out.notes == ("1 reading replaced",)
    assert abs(out.data[0, 30]) < 1.0
    np.testing.assert_array_equal(out.data[1], before[1])
    changed = out.data != before
    assert changed.sum() == 1 and changed[0, 30]


def test_despike_notes_plural():
    data = np.zeros((1, 60))
    data[0, 10] = 40.0
    data[0, 40] = -40.0
    out = Despike().apply(MagReadings(data, MagSetup()))
    assert out.notes == ("2 readings replaced",)


def test_despike_never_touches_nan():
    data = np.zeros((1, 40))
    data[0, 20] = 30.0
    data[0, 19] = np.nan
    data[0, 21] = np.nan
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = Despike().apply(MagReadings(data, MagSetup()))
    assert np.isnan(out.data[0, 19]) and np.isnan(out.data[0, 21])
    assert out.data[0, 20] == 0.0
    np.testing.assert_array_equal(np.isnan(out.data), np.isnan(data))
    allnan = np.full((1, 12), np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = Despike().apply(MagReadings(allnan, MagSetup()))
    assert np.isnan(out.data).all()


def test_mag_steps_are_mag_only_in_menus():
    assert all("mag_zero" not in names for _, names in grouped_steps())
    assert grouped_steps("mag") == [("Magnetometer", ["mag_zero", "mag_destripe", "mag_despike"])]
    assert step_instrument("dewow") == "gpr"
    assert step_instrument("mag_zero") == "mag"
    assert MAG_STEPS == ("mag_zero", "mag_destripe", "mag_despike")


def test_a_mag_stack_runs_through_stepstack():
    rng = np.random.default_rng(2)
    data = rng.normal(size=(8, 30)) + 5.0
    stack = StepStack.from_dicts(default_mag_stack())
    stack.source = MagReadings(data, MagSetup())
    assert stack.zero_ns() == 0.0
    assert stack.result().notes[0].startswith("moved")
    assert stack.intermediate(1).notes == stack.result().notes[:1]
    assert stack.result_bypassing(0).notes == ()
    np.testing.assert_allclose(stack.difference(0).data, data - stack.result().data)


def test_default_mag_stack_is_zero_on_and_the_rest_off():
    d = default_mag_stack()
    assert [(e["step"], e["enabled"]) for e in d] == [
        ("mag_zero", True),
        ("mag_destripe", False),
        ("mag_despike", False),
    ]
    assert d[2]["params"] == default_params("mag_despike")


@pytest.mark.parametrize("name", MAG_STEPS)
def test_every_mag_step_builds_applies_and_keeps_input(name):
    rng = np.random.default_rng(3)
    data = rng.normal(size=(8, 30))
    data[2, 4] = np.nan
    before = data.copy()
    step = build_step(name, **default_params(name))
    out = step.apply(MagReadings(data, MagSetup()))
    np.testing.assert_array_equal(data, before)
    np.testing.assert_array_equal(np.isnan(out.data), np.isnan(data))
    assert len(out.notes) == 1
    assert name in available_steps()


def _gappy(seed=2):
    rng = np.random.default_rng(seed)
    data = rng.normal(5.0, 2.0, size=(12, 40))
    data[rng.random(data.shape) < 0.3] = np.nan
    data[3] = np.nan  # an all-NaN traverse
    data[7, :9] = np.nan  # a run longer than any small window
    return data


@pytest.mark.parametrize("width", [1, 2, 3, 4, 5, 9])
def test_the_median_matches_numpys_and_is_quiet(width):
    """`_nanmedian` gives np.nanmedian's numbers, NaN for an all-NaN slice,
    and never warns (#306 item 5)."""
    from nsgeo.mag.steps import _nanmedian, _windows

    data = _gappy()
    half = width // 2
    padded = np.full((data.shape[0], data.shape[1] + 2 * half), np.nan)
    padded[:, half : half + data.shape[1]] = data
    wins = _windows(padded, data.shape[1], width) if width > 1 else data[..., None]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        want_windows = np.nanmedian(wins, axis=-1)
        want_all = np.nanmedian(data)
        want_rows = np.nanmedian(data, axis=1)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        np.testing.assert_array_equal(_nanmedian(wins, axis=-1), want_windows)
        assert _nanmedian(data) == want_all
        np.testing.assert_array_equal(_nanmedian(data, axis=1), want_rows)
        assert np.isnan(_nanmedian(np.full((3, 3), np.nan)))


def test_the_steps_never_touch_the_warnings_filters(monkeypatch):
    """The filters are process-global, so a step that changes them is not safe
    off the GUI thread (#306 item 5)."""

    import nsgeo.mag.steps as steps

    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError(f"a mag step used warnings.{name}, which is process-global")

    monkeypatch.setattr(steps, "warnings", Forbidden(), raising=False)
    rec = MagReadings(_gappy(), MagSetup())
    for step in (ZeroGrid(), Destripe("groups"), Destripe("traverses"), Despike()):
        out = step.apply(rec)
        np.testing.assert_array_equal(np.isnan(out.data), np.isnan(rec.data))


def test_the_median_of_nothing_or_of_infinities_is_quiet():
    from nsgeo.mag.steps import _nanmedian

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert np.isnan(_nanmedian(np.empty(0)))
        assert _nanmedian(np.empty((3, 0)), axis=-1).shape == (3,)
        assert np.isnan(_nanmedian(np.empty((3, 0)), axis=-1)).all()
        assert np.isnan(_nanmedian(np.array([-np.inf, np.inf])))
        assert _nanmedian(np.array([1.0, np.inf, np.inf])) == np.inf


def test_the_steps_are_quiet_on_all_nan_groups_and_windows():
    """Run with warnings as errors: a group or window with no readings must not
    warn, now that no step silences warnings around it (#306 item 5)."""
    import nsgeo.mag.steps as steps

    assert not hasattr(steps, "warnings")
    rec = MagReadings(_gappy(), MagSetup())
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for step in (ZeroGrid(), Destripe("groups"), Destripe("traverses"), Despike()):
            step.apply(rec)
        ZeroGrid().apply(MagReadings(np.full((4, 8), np.nan), MagSetup()))
