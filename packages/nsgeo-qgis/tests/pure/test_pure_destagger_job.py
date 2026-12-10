from __future__ import annotations

import math
from dataclasses import replace

import nsgeo.model.survey as survey_module
import nsgeo_qgis.destagger_job as job_module
import numpy as np
import pytest
from nsgeo.destagger import (
    AxisResult,
    DestaggerResult,
    LineResult,
    LineStatus,
    MeasureStopped,
    envelope_bins,
)
from nsgeo.destagger.measure import NO_DISTANCE, ONE_WAY
from nsgeo.geometry import GridPlacement
from nsgeo.geometry.grid import Grid
from nsgeo.io.dzt import read_header, read_samples
from nsgeo.mag import MagFile, MagSetup
from nsgeo.model import Line
from nsgeo.model.survey import clear_profile_cache
from nsgeo_qgis.destagger_job import (
    JobLine,
    MagMeasureJob,
    MeasureJob,
    box_value,
    measure_summary,
    tape_ruled,
)
from plugin_testing import synthetic_dzt, synthetic_grad601


def _job_lines(tmp_path, n=4, **kw):
    out = []
    for i in range(n):
        path = synthetic_dzt(tmp_path, f"FILE__00{i + 1}.DZT", n_traces=60, **kw)
        placement = GridPlacement(
            "G", "y", 0.25 + 0.5 * i, 0.0 if i % 2 == 0 else 10.0, 1 - 2 * (i % 2)
        )
        out.append(_job_line(path.name, f"line {i + 1}", path, placement))
    return out


def _job_line(key, label, path, placement, kind="tape"):
    """A row as the dialog sends it: its ruler place at travel_shift 0 (spec §4.4)."""
    ruled = tape_ruled(Line.open(path, placement), placement)
    return JobLine(key, label, path, read_header(path), placement, ruled, kind=kind)


def _count_reads(monkeypatch):
    calls: list = []
    clear_profile_cache()  # the job reads through the gate, which reads through the model's cache
    real = survey_module.read_samples

    def counting(path, header=None):
        calls.append(path)
        return real(path, header)

    monkeypatch.setattr(survey_module, "read_samples", counting)
    return calls


def test_the_job_reads_only_lines_it_has_not_prepared(tmp_path, monkeypatch):
    lines = _job_lines(tmp_path)
    first = lines[0]
    cached = {
        first.key: envelope_bins(
            read_samples(first.path, first.header)[0], first.header.dt_ns, first.header.position_ns
        )
    }
    calls = _count_reads(monkeypatch)
    monkeypatch.setattr(job_module, "measure_destagger", lambda ls, stop: DestaggerResult({}, {}))
    job = MeasureJob(lines, cached)
    assert job.progress == (0, 3)
    job.run(lambda: False)
    assert len(calls) == 3
    assert first.path not in calls
    assert set(job.prepared) == {ln.key for ln in lines}
    assert job.progress == (3, 3)


def test_an_unreadable_file_is_recorded_not_raised(tmp_path, monkeypatch):
    lines = _job_lines(tmp_path)
    lines[1].path.unlink()
    seen: list = []

    def canned(ls, stop):
        seen.extend(ln.key for ln in ls)
        return DestaggerResult({}, {})

    monkeypatch.setattr(job_module, "measure_destagger", canned)
    job = MeasureJob(lines, {})
    job.run(lambda: False)
    assert list(job.unreadable) == [lines[1].key]
    assert job.unreadable[lines[1].key]
    assert seen == [lines[0].key, lines[2].key, lines[3].key]
    assert job.result is not None
    assert not job.stopped


def test_a_stop_between_reads_ends_the_job_quietly(tmp_path):
    lines = _job_lines(tmp_path)
    asked = []

    def stop():
        asked.append(1)
        return len(asked) > 1

    job = MeasureJob(lines, {})
    job.run(stop)
    assert job.stopped
    assert job.result is None
    assert len(job.prepared) == 1


def test_a_grid_walked_one_way_is_not_read(tmp_path, monkeypatch):
    """Nothing on it can be measured whatever the data, so the job says so at once
    instead of reading every file first (walkthrough D1)."""
    lines = [
        _job_line(ln.key, ln.label, ln.path, replace(ln.placement, direction=-1))
        for ln in _job_lines(tmp_path)
    ]
    calls = _count_reads(monkeypatch)
    job = MeasureJob(lines, {})
    assert job.progress == (0, 0)
    job.run(lambda: False)
    assert calls == []
    assert job.result is not None
    assert job.result.axes[("y", "tape")].reason == ONE_WAY
    assert not job.stopped
    labels = {ln.key: ln.label for ln in lines}
    assert measure_summary(job.result, list(labels), {}, labels) == (
        "Could not measure: every line was walked the same way, so there is no stagger "
        "to measure. Nothing was changed."
    )


def test_a_multi_channel_file_is_measured_on_its_first_channel(tmp_path, monkeypatch):
    from tests.synthetic import write_dzt

    rng = np.random.default_rng(3)
    data = (rng.normal(size=(2, 512, 40)) * 1e6).astype(np.int32)
    path = tmp_path / "TWO.DZT"
    write_dzt(path, data, n_channels=2)
    header = read_header(path)
    line = _job_line("TWO", "two", path, GridPlacement("G", "y", 0.25, 0.0, 1))
    # A neighbour walked back, so the grid is worth reading (a lone line is not).
    (back,) = _job_lines(tmp_path, n=2)[1:]
    monkeypatch.setattr(job_module, "measure_destagger", lambda ls, stop: DestaggerResult({}, {}))
    job = MeasureJob([line, back], {})
    job.run(lambda: False)
    expected = envelope_bins(read_samples(path, header)[0], header.dt_ns, header.position_ns)
    got = job.prepared["TWO"]
    assert np.array_equal(got.data, expected.data)
    assert (got.t0_ns, got.dt_ns) == (expected.t0_ns, expected.dt_ns)
    assert not np.array_equal(
        got.data,
        envelope_bins(read_samples(path, header)[1], header.dt_ns, header.position_ns).data,
    )


def _axis(axis, value, used=10, spread=0.02, reason="", kind="tape"):
    return AxisResult(axis, value, spread if value is not None else math.nan, used, reason, kind)


def _axes(*results):
    return {(a.axis, a.kind): a for a in results}


def _line(key, axis, status, value=None, reason=""):
    return LineResult(key, axis, status, value, reason)


def test_box_value_takes_the_axis_with_more_lines():
    result = DestaggerResult(_axes(_axis("x", 0.1, used=5), _axis("y", 0.2, used=9)), {})
    assert box_value(result) == 0.2
    # Ruling 14: the larger axis failed, so the smaller one that measured sets the box.
    failed = DestaggerResult(
        _axes(_axis("x", 0.1, used=5), _axis("y", None, used=9, reason="r")), {}
    )
    assert box_value(failed) == 0.1
    none = DestaggerResult(_axes(_axis("x", None, reason="a"), _axis("y", None, reason="b")), {})
    assert box_value(none) is None
    assert box_value(DestaggerResult({}, {})) is None


LABELS = {f"k{i}": f"L{i}" for i in range(12)}


def test_summary_words():
    ok = DestaggerResult(_axes(_axis("y", 0.152, used=58, spread=0.011)), {})
    assert measure_summary(ok, [], {}, LABELS) == "Measured +0.152 m from 58 lines (±0.011 m)."

    two = DestaggerResult(
        _axes(_axis("x", -0.1, used=8, spread=0.02), _axis("y", 0.2, used=9, spread=0.03)), {}
    )
    assert measure_summary(two, [], {}, LABELS) == (
        "Along x: measured -0.100 m from 8 lines (±0.020 m). "
        "Along y: measured +0.200 m from 9 lines (±0.030 m)."
    )

    reason = "every line was walked the same way, so there is no stagger to measure"
    one_failed = DestaggerResult(_axes(_axis("y", None, reason=reason)), {})
    assert measure_summary(one_failed, ["k0"], {}, LABELS) == (
        f"Could not measure: {reason}. Nothing was changed."
    )

    half = DestaggerResult(
        _axes(_axis("x", 0.1, used=8, spread=0.02), _axis("y", None, reason="why")), {}
    )
    assert measure_summary(half, [], {}, LABELS) == (
        "Along x: measured +0.100 m from 8 lines (±0.020 m). "
        "Along y: could not measure (why); nothing changed there."
    )
    both = DestaggerResult(_axes(_axis("x", None, reason="a"), _axis("y", None, reason="b")), {})
    assert measure_summary(both, ["k0"], {}, LABELS) == (
        "Along x: could not measure (a); nothing changed there. "
        "Along y: could not measure (b); nothing changed there."
    )


def test_summary_names_the_kind_when_both_were_measured():
    both = DestaggerResult(
        _axes(
            _axis("y", 0.1, used=8, spread=0.01),
            _axis("y", 0.24, used=6, spread=0.02, kind="gps"),
        ),
        {},
    )
    assert measure_summary(both, [], {}, LABELS) == (
        "Along y, tape lines: measured +0.100 m from 8 lines (±0.010 m). "
        "Along y, GPS lines: measured +0.240 m from 6 lines (±0.020 m). "
        "The Destagger box holds the tape lines' value."
    )
    half = DestaggerResult(
        _axes(_axis("y", 0.1, used=8, spread=0.01), _axis("y", None, reason="why", kind="gps")),
        {},
    )
    assert measure_summary(half, [], {}, LABELS) == (
        "Along y, tape lines: measured +0.100 m from 8 lines (±0.010 m). "
        "Along y, GPS lines: could not measure (why); nothing changed there. "
        "The Destagger box holds the tape lines' value."
    )
    # The box takes the measured group with the most lines, whatever its kind.
    assert box_value(both) == 0.1


def test_summary_says_which_kind_went_into_the_box():
    """Spec §4.4: with both kinds in the result, the summary says whose value the box took."""
    gps_more = DestaggerResult(
        _axes(
            _axis("y", 0.1, used=4, spread=0.01),
            _axis("y", 0.24, used=9, spread=0.02, kind="gps"),
        ),
        {},
    )
    assert box_value(gps_more) == 0.24
    assert measure_summary(gps_more, [], {}, LABELS).endswith(
        "Along y, GPS lines: measured +0.240 m from 9 lines (±0.020 m). "
        "The Destagger box holds the GPS lines' value."
    )
    # After the line groups too, and in the tooltip's full version.
    named = measure_summary(gps_more, ["k1"], {}, LABELS, limit=None)
    assert named.endswith("The Destagger box holds the GPS lines' value.")
    # Nothing measured: nothing went into the box, so nothing is said about it.
    neither = DestaggerResult(
        _axes(_axis("y", None, reason="a"), _axis("y", None, reason="b", kind="gps")), {}
    )
    assert box_value(neither) is None
    assert "Destagger box" not in measure_summary(neither, [], {}, LABELS)
    # One kind: unchanged, never a word about the box.
    tape = DestaggerResult(_axes(_axis("x", 0.1, used=5), _axis("y", 0.2, used=9)), {})
    assert "Destagger box" not in measure_summary(tape, [], {}, LABELS)


def test_summary_of_gps_lines_alone_reads_as_before():
    gps = DestaggerResult(_axes(_axis("y", 0.24, used=6, spread=0.02, kind="gps")), {})
    assert measure_summary(gps, [], {}, LABELS) == "Measured +0.240 m from 6 lines (±0.020 m)."
    two = DestaggerResult(
        _axes(_axis("x", -0.1, used=8, kind="gps"), _axis("y", 0.2, used=9, kind="gps")), {}
    )
    assert measure_summary(two, [], {}, LABELS) == (
        "Along x: measured -0.100 m from 8 lines (±0.020 m). "
        "Along y: measured +0.200 m from 9 lines (±0.020 m)."
    )


def test_the_job_measures_each_row_on_its_ruler_and_by_kind(tmp_path, monkeypatch):
    lines = _job_lines(tmp_path)
    lines[3] = replace(lines[3], kind="gps")
    seen: list = []

    def canned(ls, stop):
        seen.extend(ls)
        return DestaggerResult({}, {})

    monkeypatch.setattr(job_module, "measure_destagger", canned)
    MeasureJob(lines, {}).run(lambda: False)
    assert [ln.kind for ln in seen] == ["tape", "tape", "tape", "gps"]
    assert all(got.ruled is sent.ruled for got, sent in zip(seen, lines))


def test_a_one_way_kind_beside_a_one_way_kind_is_not_read(tmp_path, monkeypatch):
    """Tape rows all walked forward and GPS rows all walked back: neither kind was walked
    both ways among its own, so nothing is read (kinds are measured apart, spec §4.4)."""
    lines = _job_lines(tmp_path)
    lines = [replace(ln, kind="gps") if ln.ruled.direction < 0 else ln for ln in lines]
    calls = _count_reads(monkeypatch)
    job = MeasureJob(lines, {})
    job.run(lambda: False)
    assert calls == []
    assert job.result is not None
    assert list(job.result.axes) == [("y", "tape"), ("y", "gps")]


def test_a_tape_row_recorded_on_a_timer_is_named_not_raised(tmp_path):
    """It has no distance, so it has no ruler place to read: Measure leaves it out as
    before, with its reason."""
    lines = _job_lines(tmp_path)
    path = synthetic_dzt(tmp_path / "timer", "TIMER.DZT", n_traces=60, traces_per_metre=0.0)
    lines.append(_job_line("timer", "timer", path, GridPlacement("G", "y", 2.25, 0.0, 1)))
    job = MeasureJob(lines, {})
    job.run(lambda: False)
    assert job.result is not None
    assert job.result.lines["timer"].reason == NO_DISTANCE


def test_summary_groups():
    lines = {
        "k0": _line("k0", "y", LineStatus.GRID, 0.1),
        "k1": _line("k1", "y", LineStatus.OWN, 0.25),
        "k2": _line("k2", "y", LineStatus.OWN, -0.05),
        "k3": _line("k3", "y", LineStatus.CHANGES, 0.1),
        "k4": _line("k4", "y", LineStatus.NO_MATCH, 0.1),
        "k5": _line("k5", "y", LineStatus.NOT_MEASURED, None, "too short to measure"),
        "k6": _line(
            "k6", "y", LineStatus.NOT_MEASURED, None, "no line walked the other way beside it"
        ),
        "k9": _line("k9", "y", LineStatus.OWN, 0.9),
    }
    result = DestaggerResult(_axes(_axis("y", 0.1, used=6, spread=0.01)), lines)
    filled = ["k0", "k1", "k2", "k3", "k4", "k5", "k6", "k7"]
    text = measure_summary(result, filled, {"k7": "boom"}, LABELS)
    assert text == (
        "Measured +0.100 m from 6 lines (±0.010 m). "
        "Own values: L1 +0.250, L2 -0.050. "
        "Left at the grid value: L3 changes partway along; L4 has no clear match. "
        "Not measured, left as they were: L5 (too short to measure); "
        "L6 (no line walked the other way beside it); L7 (could not be read: boom)."
    )  # k9 is not a filled row, so it is not named


def test_summary_names_at_most_six_per_group():
    lines = {f"k{i}": _line(f"k{i}", "y", LineStatus.OWN, 0.2 + i / 100) for i in range(9)}
    result = DestaggerResult(_axes(_axis("y", 0.1, used=9, spread=0.01)), lines)
    text = measure_summary(result, list(lines), {}, LABELS)
    assert text.endswith("L5 +0.250, and 3 more.")
    assert "L6" not in text


def test_box_value_of_a_single_axis():
    assert box_value(DestaggerResult(_axes(_axis("x", 0.3, used=3)), {})) == 0.3


def test_the_cap_applies_to_the_semicolon_groups_too():
    lines = {
        f"k{i}": _line(f"k{i}", "y", LineStatus.CHANGES if i % 2 else LineStatus.NO_MATCH, 0.1)
        for i in range(8)
    }
    result = DestaggerResult(_axes(_axis("y", 0.1, used=8, spread=0.01)), lines)
    text = measure_summary(result, list(lines), {}, LABELS)
    assert text.endswith("L5 changes partway along; and 2 more.")
    assert "L6" not in text


def test_when_no_line_could_be_read_the_summary_says_so():
    result = DestaggerResult({}, {})
    text = measure_summary(result, ["k0", "k1"], {"k0": "gone", "k1": "bad"}, LABELS)
    assert text == (
        "Could not measure: no line could be read. Nothing was changed. "
        "Not measured, left as they were: L0 (could not be read: gone); "
        "L1 (could not be read: bad)."
    )


def test_when_every_axis_failed_the_excluded_lines_are_still_named():
    reason = "none of the grid's lines could be measured"
    lines = {
        "k0": _line("k0", "y", LineStatus.NOT_MEASURED, None, "too short to measure"),
        "k1": _line("k1", "y", LineStatus.NOT_MEASURED, None, "too short to measure"),
        "k2": _line(
            "k2", "y", LineStatus.NOT_MEASURED, None, "no line walked the other way beside it"
        ),
        "k3": _line(
            "k3", "y", LineStatus.NOT_MEASURED, None, "its grid's value could not be measured"
        ),
    }
    result = DestaggerResult(_axes(_axis("y", None, used=0, reason=reason)), lines)
    text = measure_summary(result, ["k0", "k1", "k2", "k3", "k4"], {"k4": "gone"}, LABELS)
    assert text == (
        f"Could not measure: {reason}. Nothing was changed. "
        "Not measured, left as they were: L0 (too short to measure); "
        "L1 (too short to measure); L4 (could not be read: gone)."
    )


def test_a_one_way_summary_is_only_the_failure_sentence():
    reason = "every line was walked the same way, so there is no stagger to measure"
    lines = {
        f"k{i}": _line(
            f"k{i}", "y", LineStatus.NOT_MEASURED, None, "no line walked the other way beside it"
        )
        for i in range(4)
    }
    result = DestaggerResult(_axes(_axis("y", None, reason=reason)), lines)
    assert measure_summary(result, list(lines), {}, LABELS) == (
        f"Could not measure: {reason}. Nothing was changed."
    )


def test_no_limit_names_every_line():
    lines = {f"k{i}": _line(f"k{i}", "y", LineStatus.OWN, 0.2 + i / 100) for i in range(9)}
    result = DestaggerResult(_axes(_axis("y", 0.1, used=9, spread=0.01)), lines)
    text = measure_summary(result, list(lines), {}, LABELS, limit=None)
    assert "more" not in text
    assert text.endswith("L8 +0.280.")


# ---- magnetometer traverses (M19b Plan B) --------------------------------------------


def _mag(tmp_path):
    """8 traverses of 32 readings on a 4 x 4 m mag grid."""
    path = synthetic_grad601(tmp_path / "mag", "m.dat")
    grid = Grid("M", (0.0, 0.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag")
    return MagFile.open(path, "M", MagSetup()), grid


def test_mag_job_measures_the_rows_it_was_given(tmp_path, monkeypatch):
    mag, grid = _mag(tmp_path)
    placed = mag.traverses(grid)
    seen = []
    empty = DestaggerResult({}, {})
    monkeypatch.setattr(job_module, "measure_mag", lambda lines, stop: seen.append(lines) or empty)
    rows = {"m#2": (1, placed[1].placement), "m#3": (2, placed[2].placement)}
    job = MagMeasureJob(mag, grid, rows)
    assert job.progress == (0, 0)
    job.run(lambda: False)
    assert [ln.key for ln in seen[0]] == ["m#2", "m#3"]
    assert np.array_equal(seen[0][1].readings, placed[2].walked(mag.readings()[2]))
    assert job.prepared == {} and job.unreadable == {} and not job.stopped
    assert job.result is empty


def test_mag_job_stopped_keeps_no_result(tmp_path, monkeypatch):
    mag, grid = _mag(tmp_path)

    def stopped(lines, stop):
        raise MeasureStopped()

    monkeypatch.setattr(job_module, "measure_mag", stopped)
    job = MagMeasureJob(mag, grid, {"m#1": (0, mag.traverses(grid)[0].placement)})
    job.run(lambda: True)
    assert job.stopped and job.result is None


def test_mag_job_lets_a_missing_file_raise_for_the_refiner_to_report(tmp_path):
    mag, grid = _mag(tmp_path)
    rows = {"m#1": (0, mag.traverses(grid)[0].placement)}
    mag.path.unlink()
    with pytest.raises(OSError):
        MagMeasureJob(mag, grid, rows).run(lambda: False)


def test_the_summary_can_name_traverses():
    result = DestaggerResult(_axes(_axis("y", -0.25, used=24, spread=0.01)), {})
    assert measure_summary(result, [], {}, LABELS, noun="traverses") == (
        "Measured -0.250 m from 24 traverses (±0.010 m)."
    )
    two = DestaggerResult(
        _axes(_axis("x", -0.1, used=8, spread=0.02), _axis("y", 0.2, used=9, spread=0.03)), {}
    )
    assert "from 8 traverses" in measure_summary(two, [], {}, LABELS, noun="traverses")
    assert measure_summary(result, [], {}, LABELS) == (
        "Measured -0.250 m from 24 lines (±0.010 m)."
    )
