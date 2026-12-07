"""#180: a slice coloured with the user's own QGIS symbology."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo.render import colormap
from nsgeo_qgis import own_colours
from nsgeo_qgis.slice_layer import build_shader
from osgeo import gdal
from qgis.core import (
    QgsColorRampShader,
    QgsContrastEnhancement,
    QgsCoordinateReferenceSystem,
    QgsRasterLayer,
    QgsRasterMinMaxOrigin,
    QgsSingleBandGrayRenderer,
    QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt import sip

#: 20 columns by 10 rows, 1 m cells, top-left at (500000, 4000010).
GT = (500000.0, 1.0, 0.0, 4000010.0, 0.0, -1.0)


def _tif(path, array):
    ds = gdal.GetDriverByName("GTiff").Create(str(path), array.shape[1], array.shape[0], 1, 6)
    ds.SetGeoTransform(GT)
    ds.SetProjection(QgsCoordinateReferenceSystem("EPSG:32616").toWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(float("nan"))
    band.WriteArray(array)
    ds.Close()


def _ramp_values():
    return np.tile(np.linspace(-4.0, 6.0, 20, dtype=np.float32), (10, 1))


@pytest.fixture
def layer(qgis_app, tmp_path):
    path = tmp_path / "slice.tif"
    _tif(path, _ramp_values())
    made = QgsRasterLayer(str(path), "slice", "gdal")
    assert made.isValid()
    yield made
    # Gone before QGIS exits: pytest keeps the last test's fixture values
    # until after the session's teardown, and a layer that outlives
    # `exitQgis()` crashes the process at exit.
    sip.delete(made)


def _shade(renderer, value):
    ok, r, g, b, _ = renderer.shader().rasterShaderFunction().shade(value)
    assert ok
    return (r, g, b)


def _set_origin(layer, limits, extent=QgsRasterMinMaxOrigin.Extent.WholeRaster, **kwargs):
    renderer = layer.renderer().clone()
    origin = renderer.minMaxOrigin()
    origin.setLimits(limits)
    origin.setExtent(extent)
    origin.setStatAccuracy(QgsRasterMinMaxOrigin.StatAccuracy.Exact)
    if "lower" in kwargs:
        origin.setCumulativeCutLower(kwargs["lower"])
        origin.setCumulativeCutUpper(kwargs["upper"])
    if "factor" in kwargs:
        origin.setStdDevFactor(kwargs["factor"])
    renderer.setMinMaxOrigin(origin)
    layer.setRenderer(renderer)


# ---- the starting point -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "unipolar"), [("seismic", False), ("grey_black_high", False), ("amp_heat", True)]
)
def test_the_seed_draws_what_the_plugin_drew(layer, name, unipolar):
    own_colours.seed_style(layer, name, 5.0, unipolar)
    ours = layer.renderer()
    theirs = QgsSingleBandPseudoColorRenderer(
        layer.dataProvider(), 1, build_shader(colormap(name), 5.0, unipolar)
    )
    lo = 0.0 if unipolar else -5.0
    for value in np.linspace(lo, 5.0, 41):
        got, want = _shade(ours, value), _shade(theirs, value)
        assert max(abs(a - b) for a, b in zip(got, want)) <= 2, (value, got, want)


def test_the_seed_is_an_editable_ramp_held_as_typed_numbers(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    renderer = layer.renderer()
    assert isinstance(renderer, QgsSingleBandPseudoColorRenderer)
    assert (renderer.classificationMin(), renderer.classificationMax()) == (-5.0, 5.0)
    assert renderer.minMaxOrigin().limits() == QgsRasterMinMaxOrigin.Limits.NotSet
    function = renderer.shader().rasterShaderFunction()
    assert function.sourceColorRamp() is not None
    assert function.sourceColorRamp().type() == "gradient"
    assert len(function.colorRampItemList()) == 3  # blue, white at zero, red


# ---- the style as text --------------------------------------------------------------------


def test_the_style_text_round_trips_onto_another_layer(layer, tmp_path):
    own_colours.seed_style(layer, "amp_heat", 2.5, True)
    text = own_colours.style_text(layer)
    other_path = tmp_path / "other.tif"
    _tif(other_path, _ramp_values())
    other = QgsRasterLayer(str(other_path), "other", "gdal")
    own_colours.apply_style_text(other, text)
    assert isinstance(other.renderer(), QgsSingleBandPseudoColorRenderer)
    assert own_colours.style_range(other) == (0.0, 2.5)
    assert own_colours.style_text(other) == text


def test_unreadable_style_text_is_refused(layer):
    with pytest.raises(ValueError):
        own_colours.apply_style_text(layer, "not a style at all <")


# ---- following QGIS's min/max settings on a new slice --------------------------------------


def test_typed_numbers_stay(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    assert not own_colours.refit(layer, _ramp_values() * 3.0, GT)
    assert own_colours.style_range(layer) == (-5.0, 5.0)


def test_a_minimum_maximum_range_is_worked_out_again_keeping_the_colours(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(layer, QgsRasterMinMaxOrigin.Limits.MinimumMaximum)
    values = _ramp_values()
    values[0, 0] = np.nan
    assert own_colours.refit(layer, values, GT)
    lo, hi = float(np.nanmin(values)), float(np.nanmax(values))
    assert own_colours.style_range(layer) == pytest.approx((lo, hi))
    items = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
    # White keeps its place along the ramp (entry 128 of 256), in the new range.
    assert [i.value for i in items] == pytest.approx([lo, lo + 128 / 255 * (hi - lo), hi])
    assert items[1].color.name() == "#ffffff"
    assert _shade(layer.renderer(), hi)[0] == 255


def test_a_cumulative_cut_uses_the_chosen_percentages(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(layer, QgsRasterMinMaxOrigin.Limits.CumulativeCut, lower=0.1, upper=0.9)
    values = _ramp_values()
    assert own_colours.refit(layer, values, GT)
    want = tuple(np.percentile(values, [10.0, 90.0]))
    assert own_colours.style_range(layer) == pytest.approx(want)


def test_a_mean_and_standard_deviation_range_uses_the_chosen_factor(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(layer, QgsRasterMinMaxOrigin.Limits.StdDev, factor=1.0)
    values = _ramp_values()
    assert own_colours.refit(layer, values, GT)
    mean, sd = float(values.mean()), float(values.std())
    assert own_colours.style_range(layer) == pytest.approx((mean - sd, mean + sd))


def test_current_canvas_fits_the_cells_in_view(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(
        layer,
        QgsRasterMinMaxOrigin.Limits.MinimumMaximum,
        extent=QgsRasterMinMaxOrigin.Extent.FixedCanvas,
    )
    values = _ramp_values()
    # The right half of the slice: columns 10..19.
    view = (500010.0, 4000000.0, 500020.0, 4000010.0)
    assert own_colours.refit(layer, values, GT, view)
    assert own_colours.style_range(layer) == pytest.approx(
        (float(values[:, 10:].min()), float(values[:, 10:].max()))
    )


def test_updated_canvas_is_left_to_qgis(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(
        layer,
        QgsRasterMinMaxOrigin.Limits.MinimumMaximum,
        extent=QgsRasterMinMaxOrigin.Extent.UpdatedCanvas,
    )
    assert not own_colours.refit(layer, _ramp_values(), GT)
    assert own_colours.legend_text(layer) == "your own colours · fitted to the map view"


def test_a_slice_with_nothing_to_fit_keeps_the_range(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(layer, QgsRasterMinMaxOrigin.Limits.MinimumMaximum)
    assert not own_colours.refit(layer, np.full((10, 20), np.nan, dtype=np.float32), GT)
    assert own_colours.style_range(layer) == (-5.0, 5.0)


def test_a_grey_renderer_takes_the_new_range_in_its_contrast_stretch(layer):
    renderer = QgsSingleBandGrayRenderer(layer.dataProvider(), 1)
    enhancement = QgsContrastEnhancement(layer.dataProvider().dataType(1))
    enhancement.setContrastEnhancementAlgorithm(
        QgsContrastEnhancement.ContrastEnhancementAlgorithm.StretchToMinimumMaximum
    )
    enhancement.setMinimumValue(0.0)
    enhancement.setMaximumValue(1.0)
    renderer.setContrastEnhancement(enhancement)
    layer.setRenderer(renderer)
    _set_origin(layer, QgsRasterMinMaxOrigin.Limits.MinimumMaximum)
    assert own_colours.refit(layer, _ramp_values(), GT)
    assert own_colours.style_range(layer) == pytest.approx((-4.0, 6.0))


def test_a_ramp_typed_by_hand_keeps_its_proportions(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    renderer = layer.renderer().clone()
    function = renderer.shader().rasterShaderFunction()
    items = function.colorRampItemList()
    # Spend the ramp's first half on -5..-4: a hand-placed stop.
    items[1] = QgsColorRampShader.ColorRampItem(-4.0, items[1].color, "")
    function.setColorRampItemList(items)
    layer.setRenderer(renderer)
    assert own_colours.set_range(layer, 0.0, 100.0)
    moved = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
    assert [i.value for i in moved] == pytest.approx([0.0, 10.0, 100.0])


# ---- #183: the ramp's stops moved live ----------------------------------------------------


def _moved_white(position):
    """The seismic seed's ramp with its white stop moved to `position`."""
    from qgis.core import QgsGradientColorRamp, QgsGradientStop
    from qgis.PyQt.QtGui import QColor

    ramp = QgsGradientColorRamp(QColor(0, 0, 255), QColor(255, 0, 0))
    ramp.setStops([QgsGradientStop(position, QColor(255, 255, 255))])
    return ramp


def test_the_source_ramp_is_the_styles_gradient(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    ramp = own_colours.source_ramp(layer)
    assert ramp is not None and ramp.type() == "gradient"
    assert [stop.offset for stop in ramp.stops()] == [pytest.approx(0.5, abs=0.01)]
    ramp.setStops([])  # a copy: the layer's ramp is not touched
    assert len(own_colours.source_ramp(layer).stops()) == 1


def test_a_grey_renderer_has_no_ramp_to_edit(layer):
    layer.setRenderer(QgsSingleBandGrayRenderer(layer.dataProvider(), 1))
    assert own_colours.source_ramp(layer) is None
    assert not own_colours.set_ramp(layer, _moved_white(0.7))


def test_a_moved_stop_moves_its_colour_and_keeps_the_range(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    assert own_colours.set_ramp(layer, _moved_white(0.7))
    renderer = layer.renderer()
    assert own_colours.style_range(layer) == (-5.0, 5.0)
    assert renderer.minMaxOrigin().limits() == QgsRasterMinMaxOrigin.Limits.NotSet
    items = renderer.shader().rasterShaderFunction().colorRampItemList()
    assert [i.value for i in items] == pytest.approx([-5.0, 2.0, 5.0])
    assert _shade(renderer, 2.0) == (255, 255, 255)
    assert [round(s.offset, 3) for s in own_colours.source_ramp(layer).stops()] == [0.7]


def test_classes_not_placed_by_the_ramp_keep_their_values_and_take_its_colours(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    renderer = layer.renderer().clone()
    function = renderer.shader().rasterShaderFunction()
    function.setClassificationMode(QgsColorRampShader.ClassificationMode.EqualInterval)
    function.setColorRampItemList(
        [
            QgsColorRampShader.ColorRampItem(value, function.colorRampItemList()[0].color, "")
            for value in (-5.0, 0.0, 5.0)
        ]
    )
    layer.setRenderer(renderer)
    assert own_colours.set_ramp(layer, _moved_white(0.5))
    items = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
    assert [i.value for i in items] == pytest.approx([-5.0, 0.0, 5.0])
    assert [i.color.name() for i in items] == ["#0000ff", "#ffffff", "#ff0000"]


def test_the_ramp_title_gives_the_amplitudes_at_each_end(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    assert own_colours.ramp_title(layer) == "Slice colours · 0 is -5, 1 is 5"
    _set_origin(
        layer,
        QgsRasterMinMaxOrigin.Limits.MinimumMaximum,
        QgsRasterMinMaxOrigin.Extent.UpdatedCanvas,
    )
    assert own_colours.ramp_title(layer) == "Slice colours · fitted to the map view"
    assert own_colours.ramp_title(None) == "Slice colours"


def test_a_ramp_of_hundreds_of_stops_is_refitted_to_a_handful(qgis_app):
    from qgis.core import QgsStyle

    turbo = QgsStyle.defaultStyle().colorRamp("Turbo")
    assert len(turbo.stops()) > 200
    fewer = own_colours.fewer_stops(turbo, 7)
    assert fewer.type() == "gradient"
    assert len(fewer.stops()) == 5, "two ends and five between"
    assert fewer.color1().name() == turbo.color1().name()
    assert fewer.color2().name() == turbo.color2().name()
    worst = max(
        max(
            abs(a - b)
            for a, b in zip(fewer.color(x / 255).getRgb()[:3], turbo.color(x / 255).getRgb()[:3])
        )
        for x in range(256)
    )
    assert worst <= 25, "still Turbo, give or take a few levels"
    assert len(turbo.stops()) > 200, "the ramp given is not changed"


def _ramp_of(total, *, discrete=False, alpha=255):
    """A gradient of `total` stops, its two ends included."""
    from qgis.core import QgsGradientColorRamp, QgsGradientStop
    from qgis.PyQt.QtGui import QColor

    inner = [
        QgsGradientStop(i / (total - 1), QColor(i * 10 % 256, 80, 160, alpha))
        for i in range(1, total - 1)
    ]
    return QgsGradientColorRamp(QColor(0, 0, 0), QColor(255, 255, 255), discrete, inner)


@pytest.mark.parametrize(("total", "wanted"), [(7, False), (20, False), (21, True), (256, True)])
def test_a_ramp_wants_fewer_stops_above_the_most_counting_its_ends(qgis_app, total, wanted):
    """#294: Ramp… cuts a ramp of more than 20 stops, ends included."""
    assert own_colours.wants_fewer_stops(_ramp_of(total), 20) is wanted


def test_a_discrete_or_see_through_ramp_never_wants_fewer_stops(qgis_app):
    """#294: Fewer stops would change a discrete ramp's classes and drop transparency."""
    assert not own_colours.wants_fewer_stops(_ramp_of(40, discrete=True), 20)
    assert not own_colours.wants_fewer_stops(_ramp_of(40, alpha=128), 20)
    see_through_end = _ramp_of(40)
    end = see_through_end.color2()
    end.setAlpha(0)
    see_through_end.setColor2(end)
    assert not own_colours.wants_fewer_stops(see_through_end, 20)


# ---- the legend line and the crop ---------------------------------------------------------


def test_the_legend_line_names_the_range(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    assert own_colours.legend_text(layer) == "your own colours · -5 – 5"
    assert own_colours.legend_text(None) == "your own colours"


def test_crop_outside_the_slice_is_empty():
    values = _ramp_values()
    assert own_colours.crop(values, GT, (0.0, 0.0, 1.0, 1.0)).size == 0
    assert own_colours.crop(values, GT, (499000.0, 3999000.0, 501000.0, 4001000.0)).shape == (
        10,
        20,
    )


# ---- the range's rule, for the live Min and Max (#240) ------------------------------------


def test_typing_a_range_switches_a_computed_rule_to_user_defined(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(layer, QgsRasterMinMaxOrigin.Limits.CumulativeCut, lower=0.02, upper=0.98)
    assert own_colours.follows_each_slice(layer)
    assert own_colours.set_typed_range(layer, -1.5, 2.5)
    assert own_colours.style_range(layer) == pytest.approx((-1.5, 2.5))
    assert layer.renderer().minMaxOrigin().limits() == own_colours.LIMIT_TYPED
    assert not own_colours.follows_each_slice(layer)


def test_a_typed_range_keeps_the_colours_along_the_ramp(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    assert own_colours.set_typed_range(layer, -1.0, 3.0)
    items = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
    assert [i.value for i in items] == pytest.approx([-1.0, -1.0 + 128 / 255 * 4.0, 3.0])
    assert items[1].color.name() == "#ffffff"


def test_a_grey_renderer_has_no_typed_range_to_take_its_rule(layer):
    renderer = QgsSingleBandGrayRenderer(layer.dataProvider(), 1)
    layer.setRenderer(renderer)
    assert not own_colours.set_typed_range(layer, -1.0, 1.0)


def test_a_rule_read_and_put_back_works_out_again(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(layer, QgsRasterMinMaxOrigin.Limits.MinimumMaximum)
    rule = own_colours.range_rule(layer)
    assert own_colours.set_typed_range(layer, -1.0, 1.0)
    assert rule.limits() == QgsRasterMinMaxOrigin.Limits.MinimumMaximum, "a copy, not the style's"
    assert own_colours.set_range_rule(layer, rule)
    assert own_colours.style_range(layer) == pytest.approx((-1.0, 1.0)), "the rule moves no end"
    assert own_colours.follows_each_slice(layer)
    assert own_colours.refit(layer, _ramp_values(), GT)
    assert own_colours.style_range(layer) == pytest.approx((-4.0, 6.0))


def test_no_layer_has_no_rule(layer):
    assert own_colours.range_rule(None) is None
    assert not own_colours.follows_each_slice(None)


@pytest.mark.parametrize(
    ("limits", "kwargs", "text"),
    [
        ("MinimumMaximum", {}, "Range: min/max, worked out again for each depth"),
        (
            "CumulativeCut",
            {"lower": 0.02, "upper": 0.98},
            "Range: cumulative cut 2–98 %, worked out again for each depth",
        ),
        ("StdDev", {"factor": 1.5}, "Range: mean ± 1.5 SD, worked out again for each depth"),
    ],
)
def test_the_status_line_says_how_a_computed_range_is_worked_out(layer, limits, kwargs, text):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(layer, getattr(QgsRasterMinMaxOrigin.Limits, limits), **kwargs)
    assert own_colours.range_rule_text(layer) == text


def test_the_status_line_for_typed_numbers(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    assert own_colours.range_rule_text(layer) == "Range: typed, the same at every depth"


def test_the_status_line_for_updated_canvas(layer):
    own_colours.seed_style(layer, "seismic", 5.0, False)
    _set_origin(
        layer,
        QgsRasterMinMaxOrigin.Limits.MinimumMaximum,
        extent=QgsRasterMinMaxOrigin.Extent.UpdatedCanvas,
    )
    assert own_colours.range_rule_text(layer) == "Range: fitted to the map view as it draws"
    assert not own_colours.follows_each_slice(layer)
