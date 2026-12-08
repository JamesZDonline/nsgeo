"""Measure on ruled lines: tape and GPS lines apart, nothing read across a break (#134).

Synthetic lines, so the lag they share is known: one field of features, the same
under every line, and each line reads it `lag` metres ahead of where it recorded
it in its own direction of travel. A line walked forward then needs moving forward
by `lag`, and one walked back needs moving back, which is the destagger `lag`.

A break is a carry, or a step that skips trimmed traces. Each stretch between
breaks is profiled as a line of its own (spec §4.4).
"""

from __future__ import annotations

import warnings
from dataclasses import replace

import numpy as np
import pytest
from nsgeo.destagger import EnvelopeBins, LineStatus, MeasureLine, measure_destagger
from nsgeo.destagger import measure as m
from nsgeo.destagger.profiles import (
    END_TRIM_M,
    STEP_M,
    along_axis,
    bin_medians,
    line_profiles,
    time_window,
)
from nsgeo.geometry import RuledLine
from nsgeo.io.dzt import DztHeader

STEP = 0.02  # metres between traces
N_BINS = 32
DT_NS = 1.0
LENGTH = 20.0

HEADER = DztHeader(
    tag=0,
    n_samples=N_BINS * 8,
    bits=32,
    n_channels=1,
    data_offset=1024,
    samples_per_second=0.0,
    traces_per_metre=1.0 / STEP,
    range_ns=N_BINS * DT_NS,
    position_ns=0.0,
    epsr=9.0,
    antenna="",
    notes=(),
    not_a_profile="",
    zero=0,
)


def _field(seed: int = 0):
    """The envelope a line reads at each place along it: (N_BINS, len(x))."""
    rng = np.random.default_rng(seed)
    n = 160
    xs = rng.uniform(-3.0, LENGTH + 3.0, n)
    ts = rng.uniform(6.0, 28.0, n)
    hs = rng.uniform(0.5, 2.0, n)
    ws = rng.uniform(0.08, 0.3, n)
    t = DT_NS * np.arange(N_BINS)

    def at(x: np.ndarray) -> np.ndarray:
        out = np.ones((N_BINS, x.size))
        for xk, tk, hk, wk in zip(xs, ts, hs, ws):
            out += (
                hk
                * np.exp(-0.5 * ((t[:, None] - tk) / 1.5) ** 2)
                * np.exp(-0.5 * ((x[None, :] - xk) / wk) ** 2)
            )
        return out

    return at


FIELD = _field()


def _line(
    key: str,
    offset: float,
    direction: int,
    lag: float,
    kind: str = "tape",
    length: float = LENGTH,
    noise_seed: int = 0,
) -> MeasureLine:
    """A zigzag line from 0 to `length` (or back), reading the field `lag` ahead."""
    n = int(round(length / STEP)) + 1
    walked = STEP * np.arange(n)
    p = walked if direction > 0 else length - walked
    rng = np.random.default_rng(noise_seed)
    data = FIELD(p + direction * lag) + 0.05 * rng.normal(size=(N_BINS, n))
    bins = EnvelopeBins(data.astype(np.float32), 0.0, DT_NS)
    ruled = RuledLine("y", direction, offset, p, np.zeros(n - 1, dtype=bool))
    return MeasureLine(key, bins, ruled, HEADER, kind=kind)


def test_a_measure_line_of_an_unknown_kind_is_refused():
    with pytest.raises(ValueError, match="kind"):
        _line("x", 0.0, 1, 0.0, kind="radar")


def _grid(lag: float, kind: str = "tape", n: int = 6) -> list[MeasureLine]:
    """`n` zigzag lines 0.5 m apart, the first walked forward."""
    return [
        _line(f"{kind}{k}", 0.25 + 0.5 * k, 1 - 2 * (k % 2), lag, kind, noise_seed=k)
        for k in range(n)
    ]


def _without(line: MeasureLine, lo: float, hi: float) -> MeasureLine:
    """`line` with its traces between `lo` and `hi` m on the ruler taken out and the step
    across them flagged as a carry, as a GPS line carried over that stretch."""
    p = line.ruled.distance
    keep = ~((p >= lo) & (p < hi))
    kept = np.flatnonzero(keep)
    carries = np.diff(kept) > 1
    ruled = replace(line.ruled, distance=p[keep], carries=carries)
    bins = replace(line.bins, data=line.bins.data[:, keep])
    return replace(line, bins=bins, ruled=ruled)


def _profile_inputs(line: MeasureLine):
    along = line.along()
    gain = bin_medians([line.bins])
    window = time_window(line.bins.t_ns, gain)
    return along, along_axis([along]), gain, window


def test_a_carry_does_not_change_the_measured_value():
    lines = _grid(0.15, "gps")
    whole = measure_destagger(lines)
    value = whole.axes[("y", "gps")]
    assert value.destagger == pytest.approx(0.15, abs=0.02)
    broken = list(lines)
    broken[2] = _without(lines[2], 9.25, 10.75)
    assert broken[2].breaks().sum() == 1
    got = measure_destagger(broken)
    assert got.lines[broken[2].key].status is not LineStatus.NOT_MEASURED
    # The synthetic lines agree so well that the spread is a few micrometres: allow a
    # quarter of a profile step at least.
    assert got.axes[("y", "gps")].destagger == pytest.approx(
        value.destagger, abs=max(value.spread_m, STEP_M / 4)
    )


def test_filters_never_run_across_a_break():
    line = _without(_line("L", 0.25, 1, 0.0), 9.0, 10.5)
    along, axis, gain, window = _profile_inputs(line)
    (j,) = np.flatnonzero(line.breaks())
    before, after = along[j], along[j + 1]
    assert (before, after) == pytest.approx((9.0 - STEP, 10.5))

    out, valid = line_profiles(line.bins.data, along, axis, gain, window, line.breaks())
    near = (axis > before - END_TRIM_M) & (axis < after + END_TRIM_M)
    assert not valid[near].any()
    assert valid[(axis > 3.0) & (axis < 6.0)].all()
    assert valid[(axis > 14.0) & (axis < 17.0)].all()

    # The far side's data replaced with noise changes nothing on this side.
    noisy = line.bins.data.copy()
    rng = np.random.default_rng(9)
    noisy[:, j + 1 :] = rng.uniform(0.0, 5.0, size=noisy[:, j + 1 :].shape)
    out2, valid2 = line_profiles(noisy, along, axis, gain, window, line.breaks())
    assert np.array_equal(valid2, valid)
    side = valid & (axis < before)
    assert side.any()
    np.testing.assert_allclose(out2[:, side], out[:, side], rtol=0, atol=1e-12)
    assert not np.allclose(out2[:, valid & (axis > after)], out[:, valid & (axis > after)])

    # Read across, the break would be valid data.
    _, joined = line_profiles(line.bins.data, along, axis, gain, window)
    assert joined[near].any()


def test_a_trimmed_middle_is_a_break():
    line = _line("L", 0.25, -1, 0.0)
    n = line.ruled.distance.size
    numbers = np.concatenate([np.arange(0, 400), np.arange(450, n)])
    trimmed = replace(
        line, bins=replace(line.bins, data=line.bins.data[:, numbers]), trace_index=numbers
    )
    p = line.ruled.distance
    explicit = _without(line, p[449] - STEP / 2, p[400] + STEP / 2)
    assert np.array_equal(trimmed.along(), explicit.along())
    assert np.array_equal(trimmed.breaks(), explicit.breaks())
    assert np.flatnonzero(trimmed.breaks()).tolist() == [399]

    along, axis, gain, window = _profile_inputs(trimmed)
    _, by_index = line_profiles(trimmed.bins.data, along, axis, gain, window, trimmed.breaks())
    _, by_carry = line_profiles(explicit.bins.data, along, axis, gain, window, explicit.breaks())
    assert np.array_equal(by_index, by_carry)

    # Traces trimmed at an end leave no break.
    tail = np.arange(50, n)
    end_trim = replace(
        line, bins=replace(line.bins, data=line.bins.data[:, tail]), trace_index=tail
    )
    assert not end_trim.breaks().any()


def test_short_stretches_add_nothing_and_a_line_of_them_is_too_short():
    """Review Focus 4: stretches shorter than 2 x END_TRIM_M keep nothing, and a line
    made only of them is TOO_SHORT. Unbroken, the same 10 m line is long enough."""
    line = _line("short", 0.25 + 0.5 * 6, 1, 0.15, length=10.0, noise_seed=6)
    p = line.ruled.distance
    carries = np.diff(np.floor(p / 3.0)) > 0
    assert carries.sum() == 3
    broken = replace(line, ruled=replace(line.ruled, carries=carries))

    along, axis, gain, window = _profile_inputs(broken)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out, valid = line_profiles(broken.bins.data, along, axis, gain, window, broken.breaks())
        result = measure_destagger(_grid(0.15) + [broken])
    assert not valid.any()
    assert not out.any()
    assert result.lines["short"].status is LineStatus.NOT_MEASURED
    assert result.lines["short"].reason == m.TOO_SHORT

    whole = measure_destagger(_grid(0.15) + [line])
    assert whole.lines["short"].reason != m.TOO_SHORT


def test_tape_and_gps_lines_are_measured_apart():
    """Interleaved by offset: tape at 0.25, 1.25, ... and GPS at 0.75, 1.75, ...; each
    kind walked both ways among its own."""
    tape = [
        _line(f"t{k}", 0.25 + 1.0 * k, 1 - 2 * (k % 2), 0.15, "tape", noise_seed=k)
        for k in range(4)
    ]
    gps = [
        _line(f"g{k}", 0.75 + 1.0 * k, 1 - 2 * (k % 2), -0.10, "gps", noise_seed=10 + k)
        for k in range(4)
    ]
    result = measure_destagger(tape + gps)
    assert list(result.axes) == [("y", "tape"), ("y", "gps")]
    t, g = result.axes[("y", "tape")], result.axes[("y", "gps")]
    assert (t.kind, g.kind) == ("tape", "gps")
    assert t.destagger == pytest.approx(0.15, abs=0.02)
    assert g.destagger == pytest.approx(-0.10, abs=0.02)
    assert t.reason != m.ONE_WAY and g.reason != m.ONE_WAY
    assert t.lines_used == g.lines_used == 4
    for ln in tape + gps:
        assert result.lines[ln.key].status is not LineStatus.NOT_MEASURED


def test_a_gps_line_with_no_traces_per_metre_is_measured():
    lines = _grid(0.15, "gps")
    lines[1] = replace(lines[1], header=replace(HEADER, traces_per_metre=0.0))
    result = measure_destagger(lines)
    got = result.lines[lines[1].key]
    assert got.status is not LineStatus.NOT_MEASURED
    assert got.reason != m.NO_DISTANCE
    # A tape line recorded on a timer still has no distance.
    tape = _grid(0.15)
    tape[1] = replace(tape[1], header=replace(HEADER, traces_per_metre=0.0))
    assert measure_destagger(tape).lines[tape[1].key].reason == m.NO_DISTANCE


def test_one_way_is_judged_per_axis_and_kind():
    one_way = {"a": ("y", "tape", 1), "b": ("y", "tape", 1), "c": ("y", "gps", -1)}
    result = m.one_way_result(one_way)
    assert result is not None
    assert list(result.axes) == [("y", "tape"), ("y", "gps")]
    assert result.axes[("y", "tape")].reason == m.ONE_WAY
    assert result.axes[("y", "gps")].reason == m.TOO_FEW
    assert result.axes[("y", "gps")].kind == "gps"
    both = {"a": ("y", "tape", 1), "b": ("y", "gps", -1), "c": ("y", "gps", 1)}
    assert m.one_way_result(both) is None


def test_a_line_must_have_a_ruler_place_for_every_column():
    line = _line("L", 0.25, 1, 0.0)
    with pytest.raises(ValueError):
        replace(line, bins=replace(line.bins, data=line.bins.data[:, :300]))
    with pytest.raises(ValueError):
        replace(line, trace_index=np.arange(5))
