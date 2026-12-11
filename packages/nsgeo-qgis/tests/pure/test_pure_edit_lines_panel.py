from __future__ import annotations

import pytest
from nsgeo.destagger import GPS, TAPE
from nsgeo_qgis.edit_lines_panel import (
    ALL,
    CANCEL_NOTE,
    CONTROLS,
    HELP,
    MAG,
    NONE,
    ORDER_HINT,
    SOME,
    Reach,
    RowFacts,
    box_text,
    parse_number,
    parse_scale,
    parse_smooth,
    reach,
)


def _tape(n: int, **kw) -> RowFacts:
    return RowFacts(f"L{n:02d}", f"L{n:02d}", TAPE, fitted_scale=kw.pop("fitted_scale", 1.03), **kw)


SEL7 = [_tape(1), _tape(2), _tape(3), _tape(4), _tape(5, fitted_scale=1.91), _tape(6)] + [
    RowFacts("g", "FILE__025", GPS, smoothable=False)
]
MAG8 = [RowFacts(f"t{n}", f"T{n:02d}", MAG) for n in range(1, 9)]


def test_reach_counts_the_lines_a_control_changes_and_names_the_rest():
    assert reach("scale", SEL7) == Reach(6, 7, SOME, "6 of 7 · skips FILE__025 (GPS)")
    assert reach("destagger", SEL7) == Reach(7, 7, ALL, "7 of 7")
    assert reach("move", SEL7).text == "7 of 7"
    assert reach("spacing", SEL7) == Reach(1, 7, SOME, "1 of 7 · skips 6 lines (tape)")
    assert reach("smooth", SEL7) == Reach(
        0, 7, NONE, "0 of 7 · skips 6 lines (tape), FILE__025 (RTK)"
    )
    assert reach("measure", SEL7, compared=8).text == "fills 7 of 7 · compares all 8 lines"


def test_fit_names_a_line_it_would_stretch_more_than_a_fifth():
    assert reach("fit", SEL7).text == "6 of 7 · skips FILE__025 (GPS) · L05 would stretch ×1.91"
    rows = [_tape(1, fitted_scale=1.5), _tape(2, fitted_scale=0.7), _tape(3, fitted_scale=1.9)]
    assert reach("fit", rows).text == "3 of 3 · 3 lines would stretch more than 20%"


def test_fit_skips_a_tape_line_with_no_recorded_length():
    rows = [_tape(1, has_length=False), _tape(2)]
    assert reach("fit", rows) == Reach(1, 2, SOME, "1 of 2 · skips L01 (no recorded length)")


def test_measure_skips_a_gps_line_it_cannot_rule():
    rows = [*SEL7[:-1], RowFacts("g", "FILE__025", GPS, measure_skip="at an angle")]
    assert reach("measure", rows, compared=8).text == (
        "fills 6 of 7 · compares all 8 lines · skips FILE__025 (at an angle)"
    )


def test_mag_rows_are_traverses():
    assert reach("scale", MAG8) == Reach(8, 8, ALL, "8 of 8 traverses")
    assert reach("measure", MAG8[:3], compared=8) == Reach(
        3, 3, ALL, "fills 3 of 3 · compares all 8 traverses"
    )


def test_no_selection_reaches_nothing_and_says_nothing():
    assert reach("scale", []) == Reach(0, 0, NONE, "")


def test_an_unknown_control_is_refused():
    with pytest.raises(ValueError):
        reach("wobble", SEL7)


def test_box_text_shows_one_value_or_the_range():
    assert box_text([1.031, 1.031], 4) == ("1.0310", "")
    assert box_text([1.0, 1.034, 1.028], 4) == ("", "1.0000 – 1.0340 (mixed)")
    assert box_text([0.0, 20.0], 3, word=True) == ("", "mixed")
    assert box_text([], 3) == ("", "")


def test_help_covers_every_control():
    assert set(HELP) == set(CONTROLS) | {"mag_scale", "mag_destagger", "mag_measure"}
    assert HELP["measure"] == (
        "Works it out from the data. Most lines get the grid's value; "
        "a line that clearly differs gets its own."
    )


def test_fixed_copy():
    assert ORDER_HINT == (
        "If a line needs both, set Scale before Destagger: a wheel that reads short looks "
        "like stagger."
    )
    assert CANCEL_NOTE == "Cancel puts back the values from when you opened Edit lines."


@pytest.mark.parametrize(
    "parse, text, want",
    [
        (parse_scale, "0.97", 0.97),
        (parse_scale, " 1,03 ", 1.03),
        (parse_number, "-0,15", -0.15),
        (parse_number, "0", 0.0),
        (parse_smooth, "0", 0.0),
        (parse_smooth, "2,5", 2.5),
    ],
)
def test_the_parsers_take_a_comma_as_a_decimal_point(parse, text, want):
    assert parse(text) == want


@pytest.mark.parametrize(
    "parse, text, message",
    [
        (parse_scale, "0", "'0' is not a scale above 0; unchanged"),
        (parse_scale, "-1", "'-1' is not a scale above 0; unchanged"),
        (parse_scale, "nan", "'nan' is not a scale above 0; unchanged"),
        (parse_scale, "abc", "'abc' is not a scale above 0; unchanged"),
        (parse_number, "abc", "'abc' is not a number; unchanged"),
        (parse_number, "inf", "'inf' is not a number; unchanged"),
        (parse_number, "1e999", "'1e999' is not a number; unchanged"),
        (parse_smooth, "-1", "'-1' is not a smoothing of 0 m or more; unchanged"),
        (parse_smooth, "", "'' is not a smoothing of 0 m or more; unchanged"),
    ],
)
def test_the_parsers_refuse_with_the_cells_message(parse, text, message):
    with pytest.raises(ValueError) as exc:
        parse(text)
    assert str(exc.value) == message
