from __future__ import annotations

import pickle

import numpy as np
import pytest
from nsgeo.processing.base import Radargram, build_step
from nsgeo.processing.stack import StepRefused, StepStack


def source(n_samples=64, n_traces=120, seed=0):
    rng = np.random.default_rng(seed)
    band = np.linspace(4.0, 1.0, n_samples)[:, None] * np.ones((1, n_traces))
    return Radargram(data=band + rng.normal(0, 0.2, (n_samples, n_traces)), dt_ns=0.2, t0_ns=0.0)


def stack_of(*specs):
    st = StepStack()
    st.source = source()
    for name, kwargs in specs:
        st.append(build_step(name, **kwargs))
    return st


def test_empty_stack_returns_the_source_unchanged():
    st = StepStack()
    src = source()
    st.source = src
    np.testing.assert_array_equal(st.result().data, src.data)


def test_steps_apply_in_order():
    st = stack_of(("background_mean", {}))
    np.testing.assert_allclose(st.result().data.mean(axis=1), 0.0, atol=1e-12)


def test_disabled_step_is_skipped_but_keeps_its_index():
    st = stack_of(("background_mean", {}))
    st.set_enabled(0, False)
    np.testing.assert_array_equal(st.result().data, st.source.data)
    assert len(st) == 1


def test_appending_reuses_the_cached_prefix():
    st = stack_of(("dewow", {"window_ns": 4.0}))
    st.result()
    before = st.cache_size
    st.append(build_step("background_mean"))
    assert st.cache_size == before  # prefix survived
    st.result()
    assert st.cache_size == before + 1


def test_editing_a_step_invalidates_from_that_index_onward():
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    st.result()
    assert st.cache_size == 2
    st.replace_step(0, build_step("dewow", window_ns=8.0))
    assert st.cache_size == 0


def test_editing_a_later_step_keeps_the_earlier_cache():
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    st.result()
    st.replace_step(1, build_step("background_sliding", window_traces=20))
    assert st.cache_size == 1


def test_remove_and_move_invalidate_correctly():
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    st.result()
    st.move(0, 1)
    assert st.cache_size == 0
    assert [s.name for s, _ in st.entries] == ["background_mean", "dewow"]
    st.result()
    st.remove(1)
    assert st.cache_size == 1


def test_disabling_a_step_after_the_result_was_computed_changes_the_result():
    """A warm cache is the only state in which invalidation does anything.

    `test_disabled_step_is_skipped_but_keeps_its_index` toggles *before*
    ever calling `result()`, so the cache is empty and `set_enabled`'s
    `_invalidate_from` has nothing to invalidate -- with that call deleted,
    both tiers stayed green while `result()` handed back the pre-toggle
    data, off by up to 0.75 max-abs. The per-step checkbox in the
    processing dock is exactly this call, so what a user got was the
    unchanged radargram, which they could then save or apply to a whole
    grid.

    Asserts the cache emptied *and* that the data really changed, against a
    from-scratch recomputation rather than against the stack itself.
    """
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    processed = st.result().data.copy()
    assert st.cache_size == 2

    st.set_enabled(0, False)
    assert st.cache_size == 0

    after = st.result().data
    assert np.abs(after - processed).max() > 0.1
    np.testing.assert_allclose(after, build_step("background_mean").apply(st.source).data)


def test_inserting_a_step_before_a_cached_one_changes_the_result():
    """`insert` had no cache test at all, while append, replace_step, remove
    and move each had one -- and deleting its `_invalidate_from` survived
    both tiers for the same reason as `set_enabled` above. Inserting is
    reachable from the UI's drag-reorder and from applying a preset.
    """
    st = stack_of(("background_mean", {}))
    first = st.result().data.copy()
    assert st.cache_size == 1

    st.insert(0, build_step("gain_agc", window_ns=4.0))
    assert st.cache_size == 0

    after = st.result().data
    assert np.abs(after - first).max() > 0.1
    expected = build_step("background_mean").apply(
        build_step("gain_agc", window_ns=4.0).apply(st.source)
    )
    np.testing.assert_allclose(after, expected.data)

    # Inserting past the end of the cached prefix leaves that prefix alone.
    st.result()
    st.insert(2, build_step("dewow", window_ns=4.0))
    assert st.cache_size == 2


def test_setting_a_new_source_clears_everything():
    st = stack_of(("background_mean", {}))
    st.result()
    st.source = source(seed=9)
    assert st.cache_size == 0


def test_intermediate_returns_the_state_after_a_given_step():
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    mid = st.intermediate(0)
    expected = build_step("dewow", window_ns=4.0).apply(st.source)
    np.testing.assert_allclose(mid.data, expected.data)


def test_difference_shows_what_a_step_removed():
    """Nearly free because the intermediates are already cached, and it
    diagnoses over-removal of genuine flat-lying features."""
    st = stack_of(("background_mean", {}))
    diff = st.difference(0)
    np.testing.assert_allclose(
        diff.data,
        np.tile(st.source.data.mean(axis=1, keepdims=True), (1, st.source.n_traces)),
        atol=1e-9,
    )


def test_difference_rejects_an_out_of_range_index():
    st = stack_of(("background_mean", {}))
    with pytest.raises(IndexError):
        st.difference(5)


def test_difference_is_undefined_for_a_step_that_crops_samples():
    """time_zero drops rows, so before - after has no meaning; fail with a
    named error rather than numpy's broadcast message."""
    st = stack_of(("time_zero", {"mode": "sample", "sample": 8}))
    with pytest.raises(ValueError, match="changes the sample count"):
        st.difference(0)


def test_difference_refusal_counts_rows_from_one_and_names_the_title():
    """The message reaches the user unchanged, and the Processing list has
    no row numbers: "step 1" must be the first row, and the step must read
    as it does in that list (#60, #82)."""
    st = stack_of(("dewow", {"window_ns": 4.0}), ("time_zero", {"mode": "sample", "sample": 8}))
    with pytest.raises(ValueError, match=r"^step 2 \(Time zero\) changes the sample count"):
        st.difference(1)


def test_move_rejects_negative_or_out_of_range_indices():
    """A negative dst would under-invalidate and serve stale results."""
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    with pytest.raises(IndexError, match="move indices"):
        st.move(0, -1)
    with pytest.raises(IndexError, match="move indices"):
        st.move(2, 0)


def test_result_without_a_source_raises():
    with pytest.raises(ValueError, match="source"):
        StepStack().result()


def test_serialises_to_dicts():
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_svd", {"n_components": 2}))
    st.set_enabled(1, False)
    assert st.to_dicts() == [
        {"step": "dewow", "params": {"window_ns": 4.0}, "enabled": True},
        {"step": "background_svd", "params": {"n_components": 2}, "enabled": False},
    ]


def test_round_trips_through_dicts():
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    back = StepStack.from_dicts(st.to_dicts())
    back.source = st.source
    np.testing.assert_allclose(back.result().data, st.result().data)


def test_from_dicts_rejects_an_unknown_step():
    with pytest.raises(KeyError, match="available"):
        StepStack.from_dicts([{"step": "nope", "params": {}, "enabled": True}])


def test_project_round_trips_stacks(tmp_path):
    from nsgeo.geometry.grid import Grid
    from nsgeo.geometry.placement import GridPlacement
    from nsgeo.model.survey import Line, Site
    from nsgeo.project import load_site, save_site

    from tests.synthetic import write_dzt

    p = tmp_path / "L0.DZT"
    write_dzt(p, np.zeros((512, 60), dtype=np.int32))
    grid = Grid(
        id="G",
        origin=(0.0, 0.0),
        azimuth=0.0,
        size_x=20.0,
        size_y=20.0,
        crs="EPSG:32616",
        default_spacing=0.5,
    )
    line = Line.open(p, GridPlacement(grid_id="G", axis="y", offset=0.0))
    site = Site(grids=[grid], lines=[line])
    st = StepStack()
    st.append(build_step("dewow", window_ns=4.0))
    site.stacks = {"L0.DZT": st}

    out = tmp_path / "survey.nsgeo.json"
    save_site(site, out)
    back = load_site(out)
    assert back.stacks["L0.DZT"].to_dicts() == st.to_dicts()


def test_result_bypassing_skips_only_that_step():
    st = stack_of(
        ("dewow", {"window_ns": 4.0}),
        ("time_cutoff", {"end_ns": 6.0}),
        ("gain_agc", {"window_ns": 2.0}),
    )
    expected = stack_of(("dewow", {"window_ns": 4.0}), ("gain_agc", {"window_ns": 2.0})).result()
    np.testing.assert_array_equal(st.result_bypassing(1).data, expected.data)
    assert st.result_bypassing(1).n_samples == 64 and st.result().n_samples == 30


def test_result_bypassing_reuses_the_prefix_and_leaves_the_real_chain_alone():
    st = stack_of(
        ("dewow", {"window_ns": 4.0}),
        ("time_cutoff", {"end_ns": 6.0}),
        ("gain_agc", {"window_ns": 2.0}),
    )
    st.result_bypassing(1)
    assert st.cache_size == 1  # only the prefix before the bypassed step
    assert st.result().n_samples == 30


def test_result_bypassing_honours_disabled_steps_after_it():
    st = stack_of(("time_cutoff", {"end_ns": 6.0}), ("background_mean", {}))
    st.set_enabled(1, False)
    np.testing.assert_array_equal(st.result_bypassing(0).data, st.source.data)


def test_result_bypassing_rejects_an_out_of_range_index():
    with pytest.raises(IndexError, match="out of range"):
        stack_of(("dewow", {"window_ns": 4.0})).result_bypassing(1)


def test_a_cutoff_round_trips_through_dicts():
    st = stack_of(("time_cutoff", {"end_ns": 6.0}))
    again = StepStack.from_dicts(st.to_dicts())
    assert again.entries[0][0].params == {"end_ns": 6.0}


CURVE = ("gain_curve", {"points": [[0.0, 0.0], [12.0, 12.0]]})


def test_result_bypassing_several_steps_skips_each_of_them():
    st = stack_of(CURVE, ("dewow", {"window_ns": 4.0}), CURVE, ("gain_agc", {"window_ns": 2.0}))
    expected = stack_of(("dewow", {"window_ns": 4.0}), ("gain_agc", {"window_ns": 2.0})).result()
    np.testing.assert_array_equal(st.result_bypassing(0, 2).data, expected.data)


def test_result_bypassing_nothing_is_the_result():
    st = stack_of(("dewow", {"window_ns": 4.0}))
    assert st.result_bypassing() is st.result()


def test_result_bypassing_rejects_any_out_of_range_index():
    with pytest.raises(IndexError, match="out of range"):
        stack_of(("dewow", {"window_ns": 4.0})).result_bypassing(0, 5)


def test_a_bypass_survives_replacing_a_bypassed_step():
    st = stack_of(("dewow", {"window_ns": 4.0}), CURVE, ("background_mean", {}))
    first = st.result_bypassing(1)
    st.replace_step(1, build_step("gain_curve", points=[[0.0, 0.0], [12.0, 30.0]]))
    assert st.result_bypassing(1) is first


def _replace_other(st):
    st.replace_step(0, build_step("dewow", window_ns=2.0))


def _set_enabled(st):
    st.set_enabled(2, False)


def _append(st):
    st.append(build_step("gain_agc", window_ns=2.0))


def _insert(st):
    st.insert(0, build_step("dewow", window_ns=2.0))


def _remove(st):
    st.remove(2)


def _move(st):
    st.move(0, 2)


def _new_source(st):
    st.source = source(seed=1)


@pytest.mark.parametrize(
    "mutate",
    [_replace_other, _set_enabled, _append, _insert, _remove, _move, _new_source],
    ids=["replace-other", "set_enabled", "append", "insert", "remove", "move", "source"],
)
def test_a_bypass_is_recomputed_after_any_other_change(mutate):
    st = stack_of(("dewow", {"window_ns": 4.0}), CURVE, ("background_mean", {}))
    first = st.result_bypassing(1)
    mutate(st)
    got = st.result_bypassing(1)
    assert got is not first
    fresh = StepStack.from_dicts(st.to_dicts())
    fresh.source = st.source
    np.testing.assert_array_equal(got.data, fresh.result_bypassing(1).data)


def test_the_bypass_memo_holds_the_two_most_recent_sets():
    st = stack_of(("dewow", {"window_ns": 4.0}), CURVE, ("background_mean", {}))
    a = st.result_bypassing(1)
    c = st.result_bypassing(0)
    assert st.result_bypassing(1) is a  # refreshes {1}
    st.result_bypassing(2)
    assert st.result_bypassing(1) is a
    assert st.result_bypassing(0) is not c


def test_zero_ns_runs_only_up_to_the_last_enabled_time_zero(monkeypatch):
    st = stack_of(("time_zero", {"mode": "sample", "sample": 5}), ("dewow", {}))

    def boom(self, rg):
        raise AssertionError("a step after time_zero ran")

    monkeypatch.setattr(type(st.entries[1][0]), "apply", boom)
    src = st.source
    assert st.sets_time_zero() is True
    assert st.zero_ns() == pytest.approx(src.t0_ns + 5 * src.dt_ns)


def test_zero_ns_is_the_last_enabled_time_zeros():
    st = stack_of(
        ("time_zero", {"mode": "sample", "sample": 5}),
        ("time_zero", {"mode": "sample", "sample": 3}),
    )
    st.source = st.source.replace(t0_ns=-2.0, dt_ns=0.5)
    src = st.source
    assert st.zero_ns() == st.result().zero_ns
    assert st.zero_ns() == pytest.approx(src.t0_ns + 8 * src.dt_ns)


def test_zero_ns_is_the_sources_without_an_enabled_time_zero():
    st = stack_of(("time_zero", {"mode": "sample", "sample": 5}))
    st.set_enabled(0, False)
    assert st.sets_time_zero() is False
    assert st.zero_ns() == 0.0
    st.source = st.source.replace(zero_ns=-0.75)
    assert st.zero_ns() == -0.75


def test_zero_ns_without_a_source_is_an_error_only_when_one_is_needed():
    st = StepStack()
    assert st.zero_ns() == 0.0
    st.append(build_step("time_zero", mode="sample", sample=1))
    with pytest.raises(ValueError, match="no source"):
        st.zero_ns()


def refusing_stack():
    """A Dewow then a Bandpass whose top is past Nyquist at dt 0.2165 ns."""
    st = StepStack()
    rg = source()
    st.source = rg.replace(dt_ns=0.2165)
    st.append(build_step("dewow"))
    st.append(build_step("bandpass", low_mhz=100.0, high_mhz=90_000.0))
    return st


def test_a_refusing_step_is_named_by_index_and_title():
    st = refusing_stack()
    with pytest.raises(StepRefused) as caught:
        st.result()
    e = caught.value
    assert e.index == 1
    assert e.title == st.entries[1][0].title == "Bandpass"
    assert "Nyquist" in str(e)
    assert isinstance(e, ValueError)


def test_a_refusal_in_a_bypass_chain_is_named_too():
    st = refusing_stack()
    with pytest.raises(StepRefused) as caught:
        st.result_bypassing(0)
    assert caught.value.index == 1


def test_a_step_refusal_pickles():
    with pytest.raises(StepRefused) as caught:
        refusing_stack().result()
    e = pickle.loads(pickle.dumps(caught.value))
    assert (str(e), e.index, e.title) == (
        str(caught.value),
        caught.value.index,
        caught.value.title,
    )


def test_difference_and_no_source_stay_plain_value_errors():
    st = stack_of(("time_zero", {"mode": "sample", "sample": 8}))
    with pytest.raises(ValueError) as caught:
        st.difference(0)
    assert not isinstance(caught.value, StepRefused)
    with pytest.raises(ValueError) as caught:
        StepStack().result()
    assert not isinstance(caught.value, StepRefused)


def test_held_records_are_the_source_every_remembered_result_and_bypass_results():
    """#32: what a stack keeps in memory, for the session's byte budget to count."""
    st = stack_of(("dewow", {"window_ns": 4.0}), ("background_mean", {}))
    assert st.held_records() == [st.source]
    st.result()
    bypass = st.result_bypassing(0)
    held = st.held_records()
    assert held[0] is st.source
    assert st.intermediate(0) in held and st.intermediate(1) in held
    assert bypass in held
    assert len(held) == len({id(r) for r in held})  # a pass-through record is not listed twice


def test_held_records_of_a_stack_with_no_source_is_empty():
    st = StepStack()
    st.append(build_step("dewow", window_ns=4.0))
    assert st.held_records() == []


def test_a_disabled_step_passes_its_input_through_and_is_held_once():
    st = stack_of(("dewow", {"window_ns": 4.0}))
    st.set_enabled(0, False)
    st.result()
    assert st.held_records() == [st.source]


def test_a_stack_runs_on_a_magnetometer_record_too():
    """`StepStack` is generic over its record (#306): a mag grid's stack takes
    `MagReadings` as its source and gives `MagReadings` back, notes and all."""
    from nsgeo.mag import MagReadings, MagSetup, default_mag_stack

    readings = np.full((4, 8), 3.0)
    stack: StepStack[MagReadings] = StepStack.from_dicts(default_mag_stack())
    stack.source = MagReadings(readings, MagSetup())
    out = stack.result()
    assert isinstance(out, MagReadings)
    assert out.notes == ("moved -3.00 nT",)
    np.testing.assert_array_equal(out.data, np.zeros((4, 8)))
    np.testing.assert_array_equal(stack.difference(0).data, readings)
