"""The Profile panel's *Section from* toggle, and a lines cut drawn like a line (#215)."""

from __future__ import annotations

import pytest
from nsgeo.render import colormap, section_rgba8
from nsgeo_qgis.cut_sections import MODE_LINES, MODE_SLICE, CutSection
from nsgeo_qgis.render.qimage import rgba_to_qimage
from nsgeo_qgis.ui import profile_dock
from nsgeo_qgis.ui.profile_dock import CUT_MODE_KEY, PALETTE_ON_CUT_TIP, ProfileDock
from test_plugin_cut_sections import _shown_with
from test_plugin_profile_cut import _load

DEWOW = [{"step": "dewow", "params": {}, "enabled": True}]
ACROSS = [(0.5, 0.5), (4.5, 0.5)]  # crosses the lines at x = 1, 2 and 3


@pytest.fixture
def parts(qgis_app, tmp_path):
    """Grids A and B, A prepared in the Slices panel, and sections in their default mode."""
    yield from _shown_with(tmp_path, DEWOW, MODE_LINES)


def _profile(parts):
    dock, session, sections = parts
    pd = ProfileDock(session)
    pd.set_cut_sections(sections)
    return pd


@pytest.fixture
def profile(parts):
    pd = _profile(parts)
    yield (pd, *parts)
    pd.hide()
    pd.deleteLater()


def test_the_toggle_shows_only_for_a_cut_and_defaults_to_lines(profile):
    pd, dock, session, sections = profile
    assert pd.cut_mode == MODE_LINES and pd.cut_mode_combo.currentText() == "Lines"
    assert sections.mode == MODE_LINES
    assert pd.cut_mode_box.isHidden()
    line = _load(session)
    session.open_line(line)
    assert pd.cut_mode_box.isHidden()
    key = session.add_cut("A", ACROSS)
    session.open_line(key)
    assert not pd.cut_mode_box.isHidden()
    session.open_line(line)
    assert pd.cut_mode_box.isHidden()


def test_the_mode_is_remembered(parts):
    _, _, sections = parts
    pd = _profile(parts)
    pd.cut_mode_combo.setCurrentIndex(pd.cut_mode_combo.findData(MODE_SLICE))
    assert profile_dock.profile_settings().value(CUT_MODE_KEY) == MODE_SLICE
    assert sections.mode == MODE_SLICE
    pd.deleteLater()
    sections.set_mode(MODE_LINES)
    again = _profile(parts)
    assert again.cut_mode == MODE_SLICE
    assert sections.mode == MODE_SLICE  # applied when the sections are handed over
    again.deleteLater()


def test_a_remembered_value_that_is_not_a_mode_means_lines(parts):
    profile_dock.profile_settings().setValue(CUT_MODE_KEY, "wiggle")
    pd = _profile(parts)
    assert pd.cut_mode == MODE_LINES
    pd.deleteLater()


def test_the_title_counts_the_lines_crossed(profile):
    pd, dock, session, sections = profile
    key = session.add_cut("A", ACROSS)
    session.open_line(key)
    assert pd.windowTitle() == "nsgeo Profile · cut: Cut 1 · A · 4.0 m · lines, 3 crossed"


def test_switching_to_slice_redraws_the_open_cut_from_the_cube(profile):
    pd, dock, session, sections = profile
    key = session.add_cut("A", ACROSS)
    session.open_line(key)
    assert pd.windowTitle().endswith("lines, 3 crossed")
    pd.cut_mode_combo.setCurrentIndex(pd.cut_mode_combo.findData(MODE_SLICE))
    assert sections.mode == MODE_SLICE
    assert pd.windowTitle() == "nsgeo Profile · cut: Cut 1 · A · 4.0 m · Kriging"
    shown = pd.shown_cut_section(key)
    assert shown is not None and shown.mode == MODE_SLICE
    pd.cut_mode_combo.setCurrentIndex(pd.cut_mode_combo.findData(MODE_LINES))
    assert pd.windowTitle().endswith("lines, 3 crossed")


def test_a_lines_cut_uses_the_profiles_colour_table_and_display_gain(profile):
    pd, dock, session, sections = profile
    dock.transform_combo.set_value("amp_square")  # the slice is unipolar; the cut is not
    dock.palette_combo.setCurrentText("amp_black_high")
    key = session.add_cut("A", ACROSS)
    session.open_line(key)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection) and got.mode == MODE_LINES
    assert pd.colormap_combo.isEnabled() and pd.colormap_combo.toolTip() == ""
    pd.colormap_combo.setCurrentIndex(1)
    pd.percentile_slider.setValue(950)
    expected = section_rgba8(got.values, 95.0, colormap(pd.colormap_name), unipolar=False)
    assert pd.view._image == rgba_to_qimage(expected)


def test_a_slice_cut_still_uses_the_slices_palette(profile):
    pd, dock, session, sections = profile
    pd.cut_mode_combo.setCurrentIndex(pd.cut_mode_combo.findData(MODE_SLICE))
    key = session.add_cut("A", ACROSS)
    session.open_line(key)
    got = sections.section(key, build_cube=True)
    assert isinstance(got, CutSection) and got.mode == MODE_SLICE
    assert not pd.colormap_combo.isEnabled()
    assert pd.colormap_combo.toolTip() == PALETTE_ON_CUT_TIP
    expected = section_rgba8(
        got.values, pd.percentile, colormap(got.source.palette), unipolar=got.source.unipolar
    )
    assert pd.view._image == rgba_to_qimage(expected)


def test_a_cut_across_no_line_shows_the_message(profile):
    pd, dock, session, sections = profile
    key = session.add_cut("A", [(1.5, 0.2), (1.5, 0.8)])
    session.open_line(key)
    assert "crosses none of A's lines" in pd.view._message
