"""A DZT converted from pulseEKKO keeps the original header as free text in
`rh_text` (#296): the antenna frequency, the antenna separation and the line's
start and end positions. The blocks here are built in the test with the shape
such files have: CRLF lines, then LF lines, one key running on into the next
without a line break, and a trailing NUL. No survey file is used."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.io.dzt import parse_header, parse_header_text, read_header, read_samples

from tests.synthetic import write_dzt

CONVERTED = (
    b" Converted from DT1:\r\n"
    b"STARTPOS=0.000\r\n"
    b"FINALPOS=42.500\r\n"
    b"UNITS=meters\r\n"
    b"FREQ=500\r\n"
    b"ANTSEP=0.230 PULSER VOLTAGE (V)=180 NUMBER OF STACKS=4 SURVEY MODE= Reflection\n"
    b"TRIGGER MODE       = Odo\n"
    b"DATA TYPE          = I*2\n"
    b"\n\x00"
)
NONE = {"frequency_mhz": None, "antsep_m": None, "start_pos_m": None, "final_pos_m": None}


def _header(tmp_path, text: bytes | None, antenna: str = "not specified", **kw):
    path = tmp_path / "line.DZT"
    write_dzt(path, np.zeros((256, 4), dtype=np.int32), antenna=antenna, text=text, **kw)
    return read_header(path)


def _fields(h) -> dict:
    return {k: getattr(h, k) for k in NONE}


def test_a_converted_header_gives_frequency_separation_and_positions(tmp_path):
    h = _header(tmp_path, CONVERTED)
    assert h.antenna == "not specified"
    assert h.frequency_mhz == 500.0
    assert h.antsep_m == pytest.approx(0.23)
    assert h.start_pos_m == 0.0
    assert h.final_pos_m == pytest.approx(42.5)


def test_a_named_antenna_ignores_the_text(tmp_path):
    assert _fields(_header(tmp_path, CONVERTED, antenna="HS350US")) == NONE


@pytest.mark.parametrize("antenna", ["", " Not specified", "NOT SPECIFIED"])  # 14 bytes at most
def test_a_blank_or_unspecified_antenna_reads_the_text(tmp_path, antenna):
    assert _header(tmp_path, CONVERTED, antenna=antenna).antsep_m == pytest.approx(0.23)


@pytest.mark.parametrize(
    ("antenna", "named"), [("HS350US", True), ("", False), (" Not specified", False)]
)
def test_antenna_named_is_the_same_rule(tmp_path, antenna, named):
    assert _header(tmp_path, None, antenna=antenna).antenna_named is named


def test_a_header_without_text_has_none_of_the_fields(tmp_path):
    assert _fields(_header(tmp_path, None)) == NONE


def test_feet_are_converted_to_metres(tmp_path):
    h = _header(tmp_path, CONVERTED.replace(b"UNITS=meters", b"UNITS=feet"))
    assert h.antsep_m == pytest.approx(0.23 * 0.3048)
    assert h.final_pos_m == pytest.approx(42.5 * 0.3048)
    assert h.frequency_mhz == 500.0


def test_an_unknown_unit_drops_the_distances_but_keeps_the_frequency(tmp_path):
    h = _header(tmp_path, CONVERTED.replace(b"UNITS=meters", b"UNITS=furlongs"))
    assert (h.antsep_m, h.start_pos_m, h.final_pos_m) == (None, None, None)
    assert h.frequency_mhz == 500.0


def test_no_units_counts_as_metres(tmp_path):
    h = _header(tmp_path, CONVERTED.replace(b"UNITS=meters\r\n", b""))
    assert h.antsep_m == pytest.approx(0.23)


@pytest.mark.parametrize(
    ("old", "new", "dropped"),
    [
        (b"ANTSEP=0.230", b"ANTSEP=7.5", "antsep_m"),
        (b"ANTSEP=0.230", b"ANTSEP=-0.1", "antsep_m"),
        (b"ANTSEP=0.230", b"ANTSEP=nan", "antsep_m"),
        (b"FREQ=500", b"FREQ=0", "frequency_mhz"),
        (b"FREQ=500", b"FREQ=1e999", "frequency_mhz"),
        (b"FINALPOS=42.500", b"FINALPOS=1e999", "final_pos_m"),
    ],
)
def test_a_value_out_of_range_is_dropped_on_its_own(tmp_path, old, new, dropped):
    h = _header(tmp_path, CONVERTED.replace(old, new))
    assert getattr(h, dropped) is None
    kept = {k: v for k, v in _fields(h).items() if k != dropped}
    assert all(v is not None for v in kept.values()), kept


def test_spaces_around_the_equals_sign_are_allowed(tmp_path):
    h = _header(tmp_path, CONVERTED.replace(b"ANTSEP=0.230", b"ANTSEP = .5"))
    assert h.antsep_m == pytest.approx(0.5)


def test_keys_inside_other_words_do_not_match(tmp_path):
    h = _header(tmp_path, b"XFREQ=9\r\nMY_ANTSEP=3\r\nSTARTPOSX=1\r\n\x00")
    assert _fields(h) == NONE


def test_a_nul_ends_the_text(tmp_path):
    h = _header(tmp_path, CONVERTED.replace(b"FREQ=500", b"FREQ=500\x00"))
    assert h.frequency_mhz == 500.0
    assert h.antsep_m is None


@pytest.mark.parametrize(
    "kw",
    [
        {"ntext": 60000},  # claims far more than the header holds
        {"text_offset": 2000},  # starts past the 1024-byte header
        {"ntext": 0},
    ],
)
def test_a_cut_short_or_misplaced_block_never_raises(tmp_path, kw):
    h = _header(tmp_path, CONVERTED, rh_data=1, **kw)
    assert h.n_samples == 256  # the header itself still reads


def test_a_pointer_at_the_headers_own_fields_reads_nothing(tmp_path):
    path = tmp_path / "line.DZT"
    write_dzt(path, np.zeros((256, 4), dtype=np.int32), antenna="not specified", text=CONVERTED)
    raw = bytearray(path.read_bytes())
    raw[44:46] = (0).to_bytes(2, "little")
    path.write_bytes(bytes(raw))
    h = read_header(path)
    assert h.n_samples == 256
    assert _fields(h) == NONE


def test_random_bytes_never_raise(tmp_path):
    rng = np.random.default_rng(296)
    for _ in range(20):
        blob = rng.integers(0, 256, 300, dtype=np.uint8).tobytes()
        _header(tmp_path, blob)


def test_a_block_cut_short_keeps_what_came_before_the_cut(tmp_path):
    cut = CONVERTED.index(b"FREQ")
    h = _header(tmp_path, CONVERTED[:cut], ntext=len(CONVERTED))
    assert h.final_pos_m == pytest.approx(42.5)
    assert (h.frequency_mhz, h.antsep_m) == (None, None)


def test_a_block_past_1024_bytes_is_read_whole(tmp_path):
    text = b"x" * 300 + CONVERTED
    path = tmp_path / "long.DZT"
    write_dzt(
        path,
        np.zeros((256, 4), dtype=np.int32),
        antenna="not specified",
        text=text,
        text_offset=900,
        rh_data=2,
    )
    assert read_header(path).antsep_m == pytest.approx(0.23)
    # From the first 1024 bytes alone the key is past the cut: no error, no value.
    assert parse_header(path.read_bytes()[:1024]).antsep_m is None


def test_the_text_changes_no_sample(tmp_path):
    data = np.random.default_rng(1).integers(-1000, 1000, (256, 6)).astype(np.int32)
    plain, converted = tmp_path / "plain.DZT", tmp_path / "converted.DZT"
    write_dzt(plain, data, bits=16, rh_data=1, antenna="not specified")
    write_dzt(converted, data, bits=16, rh_data=1, antenna="not specified", text=CONVERTED)
    np.testing.assert_array_equal(read_samples(plain), read_samples(converted))


def test_the_readers_separation_limit_is_the_fits():
    from nsgeo.io import dzt
    from nsgeo.velocity_fit import MAX_ANTSEP_M

    assert dzt._MAX_ANTSEP_M == MAX_ANTSEP_M


def test_parse_header_text_is_the_rule_on_its_own():
    assert parse_header_text(CONVERTED, "not specified") == {
        "frequency_mhz": 500.0,
        "antsep_m": pytest.approx(0.23),
        "start_pos_m": 0.0,
        "final_pos_m": pytest.approx(42.5),
    }
    assert parse_header_text(CONVERTED, "HS350US") == {}
    assert parse_header_text(b"", "") == {}
