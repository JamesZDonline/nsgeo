"""A slice coloured with the user's own QGIS symbology (#180).

With **my own colours** chosen in the Slices panel, the live slice layer keeps
whatever the user set in Layer Properties ▸ Symbology: the colour ramp, its
interpolation, the min/max. The plugin stops replacing the renderer, and
instead does three small things here:

* `seed_style` starts the user from what the plugin was showing: its palette as
  a gradient ramp QGIS's own editor can hold (`nsgeo.render.gradient_stops`),
  at the plugin's limit, as numbers the user typed ("User defined").
* `refit` follows QGIS's own min/max settings on every new slice. Numbers the
  user typed stay. A computed range (Min/max, Cumulative cut, Mean ± SD) is
  worked out again for the new slice by the same rule (`nsgeo.render.
  display_range`), over the whole slice or the current canvas as chosen;
  "Updated canvas" is left to QGIS, which refits it as it draws. Only the two
  end values move: the colours and their spacing along the ramp stay.
* `set_typed_range`, `range_rule` / `set_range_rule` and `range_rule_text`
  serve the live ramp's Min and Max (#240): typing an end makes the range
  "User defined", as on the Symbology page; the rule it had can be put back,
  and the dialog says in a line what the range does now.
* `style_text` / `apply_style_text` carry the style as QGIS style XML (the
  Symbology category only), which is how it is remembered with the survey and
  in a saved cube, and how it reaches an export's `.qml`.

GUI thread only: everything here touches a QGIS layer.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from nsgeo.render import colormap, display_range, fitted_stops, gradient_stops
from qgis.core import (
    QgsColorRampShader,
    QgsGradientColorRamp,
    QgsGradientStop,
    QgsMapLayer,
    QgsRasterLayer,
    QgsRasterMinMaxOrigin,
    QgsRasterShader,
    QgsReadWriteContext,
    QgsSingleBandGrayRenderer,
    QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtXml import QDomDocument

#: `iface.showLayerProperties` page name for a raster's Symbology tab.
SYMBOLOGY_PAGE = "mOptsPage_Style"
#: QGIS's sample size when the min/max accuracy is "Estimate (faster)".
_ESTIMATE_SAMPLES = 250_000


def _member(enum: Any, *names: str) -> Any:
    """An enum member by its name in QGIS 3.42 and later, or by the one QGIS
    3.40 (the oldest this plugin supports) gave it."""
    for name in names:
        if hasattr(enum, name):
            return getattr(enum, name)
    raise AttributeError(f"{enum!r} has no member named any of {names}")


_LIMITS = QgsRasterMinMaxOrigin.Limits
_EXTENT = QgsRasterMinMaxOrigin.Extent
LIMIT_TYPED = _member(_LIMITS, "NotSet", "None_")  # "User defined"
LIMIT_MIN_MAX = _member(_LIMITS, "MinimumMaximum", "MinMax")
LIMIT_CUT = _member(_LIMITS, "CumulativeCut")
LIMIT_STD_DEV = _member(_LIMITS, "StdDev")
EXTENT_CANVAS = _member(_EXTENT, "FixedCanvas", "CurrentCanvas")  # "Current canvas"
EXTENT_UPDATED = _member(_EXTENT, "UpdatedCanvas")
_EXACT = _member(QgsRasterMinMaxOrigin.StatAccuracy, "Exact")

_KINDS = {
    LIMIT_MIN_MAX: "minimum_maximum",
    LIMIT_CUT: "cumulative_cut",
    LIMIT_STD_DEV: "std_dev",
}

Extent = tuple[float, float, float, float]


def seed_style(
    layer: QgsRasterLayer,
    colormap_name: str,
    limit: float,
    unipolar: bool,
    centre: float = 0.0,
) -> None:
    """Put the plugin's palette and limit on `layer` as an editable QGIS style.

    A pseudocolour renderer on band 1 whose source ramp is the palette as a
    gradient, classified continuously from it, between `centre - limit` (or 0
    for unipolar data) and `centre + limit` (or `limit`), held as user-defined numbers.
    """
    from nsgeo_qgis.slice_layer import apply_smooth_resampling

    stops = gradient_stops(colormap(colormap_name))
    ramp = QgsGradientColorRamp(
        QColor(*stops[0][1]),
        QColor(*stops[-1][1]),
        False,
        [QgsGradientStop(position, QColor(*rgb)) for position, rgb in stops[1:-1]],
    )
    lo = 0.0 if unipolar else float(centre) - float(limit)
    hi = float(limit) if unipolar else float(centre) + float(limit)
    function = QgsColorRampShader(lo, hi, ramp)
    function.setColorRampType(QgsColorRampShader.Type.Interpolated)
    function.classifyColorRamp()
    shader = QgsRasterShader(lo, hi)
    shader.setRasterShaderFunction(function)
    renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    renderer.setClassificationMin(lo)
    renderer.setClassificationMax(hi)
    origin = renderer.minMaxOrigin()
    origin.setLimits(LIMIT_TYPED)
    renderer.setMinMaxOrigin(origin)
    layer.setRenderer(renderer)
    apply_smooth_resampling(layer)


def style_text(layer: QgsRasterLayer) -> str:
    """`layer`'s symbology as QGIS style XML."""
    doc = QDomDocument()
    error = layer.exportNamedStyle(doc, QgsReadWriteContext(), QgsMapLayer.StyleCategory.Symbology)
    if error:
        raise ValueError(f"could not read the layer's style: {error}")
    return doc.toString()


def apply_style_text(layer: QgsRasterLayer, text: str) -> None:
    """Put a style from `style_text` on `layer`. Raises `ValueError` when QGIS
    cannot read it."""
    doc = QDomDocument()
    parsed = doc.setContent(text)
    if not (parsed[0] if isinstance(parsed, tuple) else bool(parsed)):
        raise ValueError("the saved colours are not a QGIS style")
    ok, error = layer.importNamedStyle(doc, QgsMapLayer.StyleCategory.Symbology)
    if not ok:
        raise ValueError(f"QGIS could not apply the saved colours: {error}")


def refit(
    layer: QgsRasterLayer,
    array: np.ndarray,
    geotransform: tuple[float, ...],
    canvas_extent: Extent | None = None,
) -> bool:
    """Work a computed min/max out again for a new slice; True when it moved.

    `array` is what the layer now reads, north-up on `geotransform`.
    `canvas_extent` is the map view in the layer's CRS, for "Current canvas".
    Typed numbers ("User defined"), "Updated canvas" (QGIS refits as it
    draws), a renderer with no min/max, and a slice with no range to fit all
    leave the style as it is.
    """
    renderer = layer.renderer()
    if renderer is None:
        return False
    origin = renderer.minMaxOrigin()
    kind = _KINDS.get(origin.limits())
    if kind is None or origin.extent() == EXTENT_UPDATED:
        return False
    values = array
    if origin.extent() == EXTENT_CANVAS and canvas_extent is not None:
        values = crop(array, geotransform, canvas_extent)
    exact = origin.statAccuracy() == _EXACT
    fitted = display_range(
        values,
        kind,
        lower=origin.cumulativeCutLower(),
        upper=origin.cumulativeCutUpper(),
        sd_factor=origin.stdDevFactor(),
        max_samples=None if exact else _ESTIMATE_SAMPLES,
    )
    if fitted is None or fitted == style_range(layer):
        return False
    return set_range(layer, *fitted)


def set_range(layer: QgsRasterLayer, lo: float, hi: float) -> bool:
    """Move the style's two end values to `lo` and `hi`, keeping the colours.

    A pseudocolour ramp's stops keep their places along it: each value moves
    in proportion. A grey renderer's contrast stretch takes the new ends.
    Other renderers have no range to move (False).
    """
    clone = _range_moved(layer.renderer(), lo, hi)
    if clone is None:
        return False
    layer.setRenderer(clone)
    return True


def set_typed_range(layer: QgsRasterLayer, lo: float, hi: float) -> bool:
    """Move the style's two ends to `lo` and `hi` as numbers typed in
    ("User defined"), as typing them on the Symbology page does (#240): a
    computed range stops being worked out again for each slice. The colours
    keep their places along the ramp, as `set_range` keeps them. One renderer
    change, so the edit is reported once. False when the style has no range
    to move."""
    clone = _range_moved(layer.renderer(), lo, hi)
    if clone is None:
        return False
    origin = QgsRasterMinMaxOrigin(clone.minMaxOrigin())
    origin.setLimits(LIMIT_TYPED)
    clone.setMinMaxOrigin(origin)
    layer.setRenderer(clone)
    return True


def _range_moved(renderer: Any, lo: float, hi: float) -> Any:
    """A clone of `renderer` with its range moved, as `set_range` describes;
    None when it has no range to move."""
    if isinstance(renderer, QgsSingleBandPseudoColorRenderer):
        clone = renderer.clone()
        function = clone.shader().rasterShaderFunction()
        if not isinstance(function, QgsColorRampShader):
            return None
        items = function.colorRampItemList()
        old = _item_range(clone)
        moved = []
        for index, item in enumerate(items):
            value = item.value
            if math.isfinite(value):
                if old is None:
                    share = index / max(len(items) - 1, 1)
                else:
                    share = (value - old[0]) / (old[1] - old[0])
                value = lo + share * (hi - lo)
            moved.append(QgsColorRampShader.ColorRampItem(value, item.color, _label(value)))
        function.setColorRampItemList(moved)
        function.setMinimumValue(lo)
        function.setMaximumValue(hi)
        clone.shader().setMinimumValue(lo)
        clone.shader().setMaximumValue(hi)
        clone.setClassificationMin(lo)
        clone.setClassificationMax(hi)
        return clone
    if isinstance(renderer, QgsSingleBandGrayRenderer) and renderer.contrastEnhancement():
        clone = renderer.clone()
        clone.contrastEnhancement().setMinimumValue(lo)
        clone.contrastEnhancement().setMaximumValue(hi)
        return clone
    return None


def range_rule(layer: QgsRasterLayer | None) -> QgsRasterMinMaxOrigin | None:
    """A copy of the style's min/max settings (#240): how its range is worked
    out, or that it is typed. None with no layer or no renderer."""
    renderer = layer.renderer() if layer is not None else None
    if renderer is None:
        return None
    return QgsRasterMinMaxOrigin(renderer.minMaxOrigin())


def set_range_rule(layer: QgsRasterLayer, rule: QgsRasterMinMaxOrigin) -> bool:
    """Put min/max settings from `range_rule` back on the style (#240). The two
    ends stay where they are until the range is next worked out (`refit`).
    False when the style has no renderer."""
    renderer = layer.renderer()
    if renderer is None:
        return False
    clone = renderer.clone()
    _keep_range(renderer, clone)
    clone.setMinMaxOrigin(QgsRasterMinMaxOrigin(rule))
    layer.setRenderer(clone)
    return True


def follows_each_slice(layer: QgsRasterLayer | None) -> bool:
    """Whether the style's range is computed and worked out again for each new
    slice (#240): Min/max, Cumulative cut or Mean ± SD over the whole slice or
    the current canvas. "Updated canvas" is QGIS's to refit, not each slice's."""
    return is_computed(range_rule(layer))


def is_computed(rule: QgsRasterMinMaxOrigin | None) -> bool:
    """Whether min/max settings from `range_rule` are worked out again for
    each new slice, as `follows_each_slice` says of a layer's."""
    return rule is not None and rule.limits() in _KINDS and rule.extent() != EXTENT_UPDATED


def range_rule_text(layer: QgsRasterLayer | None) -> str:
    """The live ramp's status line (#240): what the style's range does now."""
    rule = range_rule(layer)
    limits = rule.limits() if rule is not None else LIMIT_TYPED
    if limits not in _KINDS:
        return "Range: typed, the same at every depth"
    if rule.extent() == EXTENT_UPDATED:
        return "Range: fitted to the map view as it draws"
    if limits == LIMIT_CUT:
        lower, upper = rule.cumulativeCutLower() * 100.0, rule.cumulativeCutUpper() * 100.0
        how = f"cumulative cut {_number(lower)}–{_number(upper)} %"
    elif limits == LIMIT_STD_DEV:
        how = f"mean ± {_number(rule.stdDevFactor())} SD"
    else:
        how = "min/max"
    return f"Range: {how}, worked out again for each depth"


def source_ramp(layer: QgsRasterLayer | None) -> QgsGradientColorRamp | None:
    """A copy of the gradient the style's colours come from (#183), or None
    when there is none to edit: not a pseudocolour renderer, or its ramp is
    not a gradient (a preset or random ramp)."""
    function = _ramp_function(layer.renderer() if layer is not None else None)
    ramp = function.sourceColorRamp() if function is not None else None
    if not isinstance(ramp, QgsGradientColorRamp):
        return None
    return ramp.clone()


def set_ramp(layer: QgsRasterLayer, ramp: QgsGradientColorRamp) -> bool:
    """Colour the style from `ramp`, keeping its range and min/max settings
    (#183); False when the style has no ramp to replace.

    Classes placed by the ramp ("Continuous") follow its stops, as QGIS's own
    Classify does. Classes placed otherwise (equal interval, quantile, typed)
    keep their values and take the ramp's colour at each.
    """
    renderer = layer.renderer()
    if _ramp_function(renderer) is None:
        return False
    shown = _pseudocolour_range(renderer)
    clone = renderer.clone()
    function = clone.shader().rasterShaderFunction()
    function.setSourceColorRamp(ramp.clone())
    if shown is not None:
        lo, hi = shown
        function.setMinimumValue(lo)
        function.setMaximumValue(hi)
        clone.setClassificationMin(lo)
        clone.setClassificationMax(hi)
    if function.classificationMode() == QgsColorRampShader.ClassificationMode.Continuous:
        function.classifyColorRamp()
    else:
        items = function.colorRampItemList()
        span = (shown[1] - shown[0]) if shown is not None and shown[1] > shown[0] else None
        recoloured = []
        for index, item in enumerate(items):
            if span is not None and math.isfinite(item.value):
                share = (item.value - shown[0]) / span
            else:
                share = index / max(len(items) - 1, 1)
            colour = ramp.color(min(max(share, 0.0), 1.0))
            recoloured.append(QgsColorRampShader.ColorRampItem(item.value, colour, item.label))
        function.setColorRampItemList(recoloured)
    layer.setRenderer(clone)
    return True


def fewer_stops(ramp: QgsGradientColorRamp, count: int) -> QgsGradientColorRamp:
    """A copy of `ramp` redrawn with `count` stops, ends included (#183): the
    placing that strays least from it (`nsgeo.render.fitted_stops`). For a
    ramp of hundreds of stops, such as QGIS's Turbo, cut down to a handful
    to drag. Colours are fitted in red, green and blue; transparency is not
    kept. The ramp given is not changed."""
    table = np.array(
        [ramp.color(i / 255.0).getRgb()[:3] for i in range(256)],
        dtype=float,
    )
    stops = fitted_stops(table, count)
    fewer = QgsGradientColorRamp(
        QColor(*stops[0][1]),
        QColor(*stops[-1][1]),
        ramp.isDiscrete(),
        [QgsGradientStop(position, QColor(*rgb)) for position, rgb in stops[1:-1]],
    )
    return fewer


def wants_fewer_stops(ramp: QgsGradientColorRamp, most: int) -> bool:
    """Whether Ramp… should cut `ramp` down as it opens (#294): more than
    `most` stops, its two ends counted as the Fewer stops box counts them,
    on a continuous ramp that is opaque throughout. Fewer stops would change
    a discrete ramp's classes and drop transparency, so those are left as
    they are."""
    if ramp.isDiscrete() or len(ramp.stops()) + 2 <= most:
        return False
    colours = [ramp.color1(), ramp.color2(), *(stop.color for stop in ramp.stops())]
    return all(colour.alpha() == 255 for colour in colours)


def ramp_title(layer: QgsRasterLayer | None) -> str:
    """The live ramp dialog's title (#183): which amplitudes the two ends of
    its 0–1 strip stand for on the slice now."""
    base = "Slice colours"
    if layer is None or layer.renderer() is None:
        return base
    origin = layer.renderer().minMaxOrigin()
    if origin.limits() in _KINDS and origin.extent() == EXTENT_UPDATED:
        return f"{base} · fitted to the map view"
    shown = style_range(layer)
    if shown is None:
        return base
    return f"{base} · 0 is {shown[0]:.3g}, 1 is {shown[1]:.3g}"


def _ramp_function(renderer: Any) -> QgsColorRampShader | None:
    """A pseudocolour renderer's colour ramp shader, else None."""
    if not isinstance(renderer, QgsSingleBandPseudoColorRenderer) or renderer.shader() is None:
        return None
    function = renderer.shader().rasterShaderFunction()
    return function if isinstance(function, QgsColorRampShader) else None


def style_range(layer: QgsRasterLayer) -> tuple[float, float] | None:
    """The two end values the style colours between, or None if it has none."""
    renderer = layer.renderer()
    if isinstance(renderer, QgsSingleBandPseudoColorRenderer):
        shown = _pseudocolour_range(renderer)
        if shown is None:
            return None
        lo, hi = shown
    elif isinstance(renderer, QgsSingleBandGrayRenderer) and renderer.contrastEnhancement():
        enhancement = renderer.contrastEnhancement()
        lo, hi = enhancement.minimumValue(), enhancement.maximumValue()
    else:
        return None
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return None
    return float(lo), float(hi)


def legend_text(layer: QgsRasterLayer | None) -> str:
    """The Slices panel's Legend line while the slice wears the user's colours."""
    base = "your own colours"
    if layer is None or layer.renderer() is None:
        return base
    origin = layer.renderer().minMaxOrigin()
    if origin.limits() in _KINDS and origin.extent() == EXTENT_UPDATED:
        return f"{base} · fitted to the map view"
    shown = style_range(layer)
    if shown is None:
        return f"{base} (Layer Properties ▸ Symbology)"
    return f"{base} · {shown[0]:.3g} – {shown[1]:.3g}"


def crop(array: np.ndarray, geotransform: tuple[float, ...], extent: Extent) -> np.ndarray:
    """The cells of a north-up `array` that touch `extent` (xmin, ymin, xmax,
    ymax, in the array's CRS); an empty array when they do not overlap."""
    x0, px, _, y0, _, py = geotransform
    xmin, ymin, xmax, ymax = extent
    rows, cols = array.shape
    c0 = max(0, int(math.floor((xmin - x0) / px)))
    c1 = min(cols, int(math.ceil((xmax - x0) / px)))
    r0 = max(0, int(math.floor((ymax - y0) / py)))
    r1 = min(rows, int(math.ceil((ymin - y0) / py)))
    if c1 <= c0 or r1 <= r0:
        return array[:0, :0]
    return array[r0:r1, c0:c1]


def _pseudocolour_range(renderer: Any) -> tuple[float, float] | None:
    """A pseudocolour renderer's classification range. `clone()` does not copy
    the renderer's own (it reads NaN after one, measured on QGIS 3.44); its
    shader's, which it does copy, stands in."""
    lo, hi = renderer.classificationMin(), renderer.classificationMax()
    if math.isfinite(lo) and math.isfinite(hi):
        return float(lo), float(hi)
    function = renderer.shader().rasterShaderFunction() if renderer.shader() else None
    if not isinstance(function, QgsColorRampShader):
        return None
    lo, hi = function.minimumValue(), function.maximumValue()
    if math.isfinite(lo) and math.isfinite(hi):
        return float(lo), float(hi)
    finite = [item.value for item in function.colorRampItemList() if math.isfinite(item.value)]
    if finite:
        return float(finite[0]), float(finite[-1])
    return None


def _item_range(renderer: Any) -> tuple[float, float] | None:
    """The range the ramp's items were placed over: the renderer's own, else
    their first and last finite values; None when neither is a range."""
    shown = _pseudocolour_range(renderer)
    if shown is not None and shown[1] > shown[0]:
        return shown
    return None


def _keep_range(renderer: Any, clone: Any) -> None:
    """Put a pseudocolour renderer's range on its clone, which `clone()` does
    not copy (see `_pseudocolour_range`)."""
    if isinstance(renderer, QgsSingleBandPseudoColorRenderer):
        shown = _pseudocolour_range(renderer)
        if shown is not None:
            clone.setClassificationMin(shown[0])
            clone.setClassificationMax(shown[1])


def _number(value: float) -> str:
    """A percentage or factor as a person would write it: 2, 1.5, 97.5."""
    return f"{round(value, 6):g}"


def _label(value: float) -> str:
    return f"{value:.4g}" if math.isfinite(value) else ""
