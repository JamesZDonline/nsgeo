"""The velocity dialog's CSV text: pure, so it runs without QGIS."""

from __future__ import annotations

import csv
import io

from nsgeo_qgis.velocity_csv import CSV_HEADER, FitRow, csv_file_name, fits_csv


def _parse(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


def _row(**kw: object) -> FitRow:
    base: dict[str, object] = dict(
        line="L1",
        fit_id="fit-2",
        apex_ns=20.04,
        apex_trace=30,
        apex_distance_m=7.456,
        v_m_ns=0.10234,
        rms_ns=0.1234,
        points=4,
        flag="",
    )
    base.update(kw)
    return FitRow(**base)  # type: ignore[arg-type]


def test_the_header_has_no_sigma():
    assert ",".join(CSV_HEADER) == (
        "line,fit,apex_ns,apex_trace,apex_distance_m,v_m_ns,rdp,rms_ns,points,flag"
    )


def test_the_header_row():
    assert fits_csv([]).splitlines()[0] == ",".join(CSV_HEADER)


def test_a_row_at_display_precision():
    parsed = _parse(fits_csv([_row()]))
    assert parsed[1] == [
        "L1", "fit-2", "20.0", "30", "7.46", "0.102", "8.6", "0.12", "4", "",
    ]  # fmt: skip


def test_a_fit_across_a_carry_has_blank_numbers():
    flag = "crosses a carry"
    parsed = _parse(fits_csv([_row(v_m_ns=None, rms_ns=None, flag=flag)]))
    rec = dict(zip(parsed[0], parsed[1]))
    for col in ("v_m_ns", "rdp", "rms_ns"):
        assert rec[col] == ""
    assert rec["flag"] == flag


def test_no_distance_calibration_leaves_the_distance_blank():
    parsed = _parse(fits_csv([_row(apex_distance_m=None)]))
    assert dict(zip(parsed[0], parsed[1]))["apex_distance_m"] == ""


def test_a_flag_with_a_comma_survives():
    flag = "far from the other fits; applied 0.095, now 0.100"
    parsed = _parse(fits_csv([_row(flag=flag)]))
    assert parsed[1][-1] == flag


def test_file_names():
    assert csv_file_name("FILE__001") == "FILE__001-velocity-fits.csv"
    assert csv_file_name("L 1/2") == "L_1_2-velocity-fits.csv"
    assert csv_file_name("A") == "A-velocity-fits.csv"
