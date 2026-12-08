"""Amplitude-to-colour mapping for front ends. numpy only.

Display gain is not a processing step. Clip percentile, colour range, and
colormap alter how amplitude maps to colour, not the data, so dragging them
remaps a lookup table and repaints with no recomputation, and none of it is
recorded in a stack. Front ends wrap the byte arrays produced here in their
own image type (QImage, PIL, ...) and do nothing else.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

import numpy as np

__all__ = [
    "DEFAULT_COLORMAP",
    "FixedRange",
    "Normalizer",
    "PercentileClip",
    "RangeHistogram",
    "UNIPOLAR_COLORMAPS",
    "UnipolarClip",
    "colormap",
    "colormap_names",
    "decimate_columns",
    "display_range",
    "fitted_stops",
    "gradient_stops",
    "range_histogram",
    "row_envelope",
    "sample_stride",
    "section_rgba8",
    "to_index8",
    "to_index8_unipolar",
    "to_rgb8",
    "to_rgba8",
]

DEFAULT_COLORMAP = "grey_black_high"


class Normalizer(Protocol):
    """Chooses the symmetric amplitude limit that maps to the ends of the
    colour table. Bipolar data is always mapped symmetrically about zero."""

    def limit(self, data: np.ndarray) -> float: ...


def sample_stride(size: int, max_samples: int) -> int:
    """The step of the strided subsample a clip measures `size` values by: every
    value up to `max_samples`, else every `ceil(size / max_samples)`-th. One
    rule, so `limit_over_slices` can take the same values without joining them."""
    return 1 if size <= max_samples else int(math.ceil(size / max_samples))


@dataclass(frozen=True)
class PercentileClip:
    """Limit = the given percentile of |data|.

    Above `max_samples` values, a strided subsample is used, which is what
    keeps a display-gain drag interactive on a full-size radargram; the plan's
    ~120 ms normalise + LUT budget on a 512 x 6301 radargram is for that whole
    render, not for this method alone. Deterministic for a given array.

    NaN and infinite samples (e.g. an AGC divide-by-zero on an all-zero
    leading trace) are excluded before the percentile is taken, so one bad
    sample cannot collapse the limit to the all-zero fallback and blow the
    display out to saturated black/white.
    """

    percentile: float = 99.0
    max_samples: int = 200_000

    def __post_init__(self) -> None:
        if not 0.0 < self.percentile <= 100.0:
            raise ValueError(f"percentile must be in (0, 100], got {self.percentile}")
        if self.max_samples < 1:
            raise ValueError(f"max_samples must be >= 1, got {self.max_samples}")

    def limit(self, data: np.ndarray) -> float:
        flat = np.asarray(data, dtype=float).ravel()
        flat = flat[:: sample_stride(flat.size, self.max_samples)]
        finite = flat[np.isfinite(flat)]
        if finite.size == 0:
            return 1.0
        lim = float(np.percentile(np.abs(finite), self.percentile))
        return lim if lim > 0.0 else 1.0


@dataclass(frozen=True)
class FixedRange:
    """A user-chosen limit. Drop-in for PercentileClip."""

    limit_value: float

    def __post_init__(self) -> None:
        if not self.limit_value > 0.0:
            raise ValueError(f"limit_value must be positive, got {self.limit_value}")

    def limit(self, data: np.ndarray) -> float:
        return float(self.limit_value)


@dataclass(frozen=True)
class UnipolarClip:
    """Limit for data with no negative side: 0 maps to 0, limit to 255.

    Drop-in for PercentileClip, but the percentile is taken over the values
    themselves rather than their magnitudes, because they are already
    non-negative. NaN is nodata, not a value, and is excluded before the
    percentile so an unsurveyed corner cannot decide the stretch.

    For slice display, the shared stretch is a property of (cube,
    thickness), not of the cube alone: `limit()` must be computed over
    slices actually taken at the display thickness, never over
    every raw level (the per-level arrays). A window mean has far lower
    variance than the individual levels it averages, so a limit taken
    over raw levels is systematically too high for a multi-level window --
    on one realistic cube, `UnipolarClip().limit` over every raw level
    returned 2.59 where the correct limit for the displayed 10-level slice was 0.87.
    Because that bias is uniform across depth, it does not look like a
    bug: every slice renders at roughly a third of its intended
    brightness, identically at every depth, so it reads as "the data is
    dim" rather than as a wrong limit. This class does not compute the
    slice itself -- that is the caller's job, with the thickness the
    viewer actually has selected -- so this is a caller obligation this
    docstring records rather than a defect this class can check.
    """

    percentile: float = 99.0
    max_samples: int = 200_000

    def __post_init__(self) -> None:
        if not 0.0 < self.percentile <= 100.0:
            raise ValueError(f"percentile must be in (0, 100], got {self.percentile}")
        if self.max_samples < 1:
            raise ValueError(f"max_samples must be >= 1, got {self.max_samples}")

    def limit(self, data: np.ndarray) -> float:
        flat = np.asarray(data, dtype=float).ravel()
        flat = flat[:: sample_stride(flat.size, self.max_samples)]
        finite = flat[np.isfinite(flat)]
        if finite.size == 0:
            return 1.0
        lim = float(np.percentile(finite, self.percentile))
        return lim if lim > 0.0 else 1.0


def _grey(black_high: bool) -> np.ndarray:
    ramp = np.linspace(255.0, 0.0, 256) if black_high else np.linspace(0.0, 255.0, 256)
    g = np.round(ramp).astype(np.uint8)
    return np.stack([g, g, g], axis=1)


def _seismic() -> np.ndarray:
    """Blue for negative, white at zero, red for positive.

    Built from two linear segments meeting at index 128 rather than one
    `linspace(-1, 1, 256)`: with an even-sized table the single-ramp
    midpoint falls at index 127.5, not on an integer index, so no entry is
    exactly zero and the "white at zero" entry rounds to off-white. Index
    128 is where `to_index8` places a zero amplitude, so the table's zero
    must sit there exactly.
    """
    neg = np.linspace(-1.0, 0.0, 129)  # indices 0..128
    pos = np.linspace(0.0, 1.0, 128)[1:]  # indices 129..255
    t = np.concatenate([neg, pos])
    r = np.where(t < 0, 1.0 + t, 1.0)
    g = 1.0 - np.abs(t)
    b = np.where(t > 0, 1.0 - t, 1.0)
    return np.round(np.stack([r, g, b], axis=1) * 255.0).astype(np.uint8)


def _amp_heat() -> np.ndarray:
    """Black through red and orange to white: the unipolar table that reads
    as intensity rather than as a signed deviation."""
    t = np.linspace(0.0, 1.0, 256)
    r = np.clip(t * 3.0, 0.0, 1.0)
    g = np.clip(t * 3.0 - 1.0, 0.0, 1.0)
    b = np.clip(t * 3.0 - 2.0, 0.0, 1.0)
    return np.round(np.stack([r, g, b], axis=1) * 255.0).astype(np.uint8)


_COLORMAPS: dict[str, np.ndarray] = {
    "grey_black_high": _grey(black_high=True),
    "grey_white_high": _grey(black_high=False),
    "seismic": _seismic(),
    # Deliberately the same ramp as the grey_* pair above -- amp_black_high
    # and amp_white_high exist as separate names only so a slice can be
    # offered a unipolar-only choice; UNIPOLAR_COLORMAPS membership is the
    # real distinction, the bytes are identical on purpose.
    "amp_black_high": _grey(black_high=True),
    "amp_white_high": _grey(black_high=False),
    "amp_heat": _amp_heat(),
}

#: Tables meant for data with no negative side. Putting a bipolar table on
#: unipolar data is a configuration error, not a style choice: half of it
#: addresses values that cannot occur.
UNIPOLAR_COLORMAPS = frozenset({"amp_black_high", "amp_white_high", "amp_heat"})


def colormap_names(unipolar: bool | None = None) -> list[str]:
    """Table names; `unipolar` filters to (or away from) the slice tables."""
    if unipolar is None:
        return list(_COLORMAPS)
    if unipolar:
        return [n for n in _COLORMAPS if n in UNIPOLAR_COLORMAPS]
    return [n for n in _COLORMAPS if n not in UNIPOLAR_COLORMAPS]


def colormap(name: str) -> np.ndarray:
    """A (256, 3) uint8 lookup table. Returns a copy."""
    try:
        return _COLORMAPS[name].copy()
    except KeyError:
        raise KeyError(f"unknown colormap {name!r}; available: {colormap_names()}") from None


def to_index8(data: np.ndarray, limit: float) -> np.ndarray:
    """Map amplitudes to 0..255 with -limit -> 0, 0 -> 128, +limit -> 255.

    A NaN amplitude (e.g. an AGC divide-by-zero on an all-zero leading trace)
    maps to the neutral middle of the table rather than a saturated extreme,
    so a processing artifact never reads as a reflector; the isnan/any check
    is skipped past at nearly no cost on the common, NaN-free path, so
    guarding against it doesn't tax every render. Building `scaled` as one
    array reused in place (rather than a chain of temporaries) is what keeps
    this close to the plan's normalise + LUT budget; none of the in-place
    ops touch `data` itself -- `data / limit` always allocates a new array
    before it, so the caller's array is never mutated.
    """
    if not limit > 0.0:
        raise ValueError(f"limit must be positive, got {limit}")
    scaled = np.asarray(data, dtype=np.float64) / limit
    scaled += 1.0
    scaled *= 127.5
    nan_mask = np.isnan(scaled)
    if nan_mask.any():
        scaled[nan_mask] = 127.5
    np.clip(scaled, 0.0, 255.0, out=scaled)
    np.rint(scaled, out=scaled)
    return scaled.astype(np.uint8)


def to_rgb8(data: np.ndarray, limit: float, lut: np.ndarray) -> np.ndarray:
    """(H, W, 3) uint8, C-contiguous, ready to wrap as an RGB888 image."""
    lut = np.asarray(lut)
    if lut.shape != (256, 3) or lut.dtype != np.uint8:
        raise ValueError(f"lut must be a (256, 3) uint8 table, got {lut.shape} {lut.dtype}")
    return np.ascontiguousarray(lut.take(to_index8(data, limit), axis=0))


def to_index8_unipolar(data: np.ndarray, limit: float) -> np.ndarray:
    """Map 0..limit to 0..255, clipping outside.

    Non-finite samples land at 0 here and are handled properly by
    `to_rgba8`, which makes them transparent -- an 8-bit index has no spare
    entry to mean "no data", so nodata is an alpha question.
    """
    if not limit > 0.0:
        raise ValueError(f"limit must be positive, got {limit}")
    scaled = np.asarray(data, dtype=np.float64) / limit
    scaled *= 255.0
    np.nan_to_num(scaled, copy=False, nan=0.0, posinf=255.0, neginf=0.0)
    np.clip(scaled, 0.0, 255.0, out=scaled)
    np.rint(scaled, out=scaled)
    return scaled.astype(np.uint8)


def to_rgba8(data: np.ndarray, limit: float, lut: np.ndarray, *, unipolar: bool) -> np.ndarray:
    """(H, W, 4) uint8.

    Slices need real nodata: a cell with no traces under it must not paint
    as an amplitude, and zero is a perfectly ordinary amplitude, so for
    `unipolar=True` alpha is 0 wherever `data` is not finite.

    A radargram has no nodata: `to_index8` deliberately maps a NaN sample
    (e.g. an AGC divide-by-zero on an all-zero leading trace) to the
    neutral middle of the table so a processing artifact never reads as a
    reflector, and making that pixel transparent would punch a see-through
    stripe through the radargram instead of the neutral grey it paints
    today -- worse, not better. So `unipolar=False` simply reproduces
    `to_rgb8` with a fully opaque alpha channel, regardless of `data`.
    """
    lut = np.asarray(lut)
    if lut.shape != (256, 3) or lut.dtype != np.uint8:
        raise ValueError(f"lut must be a (256, 3) uint8 table, got {lut.shape} {lut.dtype}")
    values = np.asarray(data, dtype=float)
    if unipolar:
        index = to_index8_unipolar(values, limit)
        alpha = np.where(np.isfinite(values), 255, 0).astype(np.uint8)
    else:
        index = to_index8(values, limit)
        alpha = np.full(values.shape, 255, dtype=np.uint8)
    rgb = lut.take(index, axis=0)
    return np.ascontiguousarray(np.concatenate([rgb, alpha[..., None]], axis=-1))


def section_rgba8(
    values: np.ndarray, percentile: float, lut: np.ndarray, *, unipolar: bool
) -> np.ndarray:
    """(H, W, 4) uint8 for a section: blank columns and depths are transparent.

    The limit is the percentile of the finite values, as the slice panel
    takes it, falling back to 1.0 when it is not positive and finite (an empty
    or all-zero section). Alpha is 0 wherever a value is not finite, in either
    polarity: unlike a radargram, a section has real nodata (cut spec §3).
    """
    values = np.asarray(values, dtype=float)
    norm = UnipolarClip(percentile) if unipolar else PercentileClip(percentile)
    limit = norm.limit(values)
    if not (math.isfinite(limit) and limit > 0.0):
        limit = 1.0
    rgba = to_rgba8(values, limit, lut, unipolar=unipolar)
    rgba[..., 3] = np.where(np.isfinite(values), rgba[..., 3], 0)
    return rgba


def decimate_columns(data: np.ndarray, max_width: int) -> np.ndarray:
    """Block-mean along the trace axis until there are at most `max_width`
    columns. Happens after processing, never before, so the view is a
    downsampled real result. Returns `data` itself when already narrow.

    Full blocks are averaged with one reduction over whole blocks; only the
    (at most one) ragged tail block gets its own plain mean. That is
    equivalent to NaN-padding the whole array to a multiple of the block
    size and taking `nanmean` throughout, but without paying NaN-detection
    overhead on every element of every block.
    """
    if max_width < 1:
        raise ValueError(f"max_width must be >= 1, got {max_width}")
    n = data.shape[1]
    if n <= max_width:
        return data
    block = int(math.ceil(n / max_width))
    n_blocks = int(math.ceil(n / block))
    full_blocks = n // block
    out = np.empty((data.shape[0], n_blocks), dtype=np.float64)
    if full_blocks:
        full = data[:, : full_blocks * block].reshape(data.shape[0], full_blocks, block)
        out[:, :full_blocks] = full.mean(axis=2)
    if full_blocks < n_blocks:
        out[:, full_blocks] = data[:, full_blocks * block :].mean(axis=1)
    return out


def row_envelope(data: np.ndarray, percentile: float, max_traces: int = 2048) -> np.ndarray:
    """For each row, the `percentile` of |data| over the traces, shape (n_rows,).

    The amplitude envelope down the record, which a front end compares with
    the display limit to show headroom. Above `max_traces` columns a strided
    subset `data[:, ::ceil(n / max_traces)]` is used, so the answer is
    deterministic. The cap is 2048 because every real line in the corpus is
    under it, so ordinary lines get an exact answer; a strided subset
    measured up to 0.14 of the display limit off at stride 2 on a real line.

    Non-finite samples are excluded, and a row with no finite sample gives
    0.0 with no warning.
    """
    if not 0.0 < percentile <= 100.0:
        raise ValueError(f"percentile must be in (0, 100], got {percentile}")
    if max_traces < 1:
        raise ValueError(f"max_traces must be >= 1, got {max_traces}")
    arr = np.asarray(data, dtype=float)
    n = arr.shape[1]
    if n == 0:
        return np.zeros(arr.shape[0])
    if n > max_traces:
        arr = arr[:, :: math.ceil(n / max_traces)]
    mags = np.abs(arr)
    finite = np.isfinite(mags)
    if finite.all():
        return np.asarray(np.percentile(mags, percentile, axis=1), dtype=float)
    mags = np.where(finite, mags, np.nan)
    out = np.zeros(mags.shape[0])
    has = finite.any(axis=1)
    if has.any():
        out[has] = np.nanpercentile(mags[has], percentile, axis=1)
    return out


def gradient_stops(
    lut: np.ndarray, tolerance: float = 1.0
) -> list[tuple[float, tuple[int, int, int]]]:
    """The fewest colour stops that redraw `lut` by straight-line blending.

    A (256, 3) table becomes `[(position, (r, g, b)), ...]`, positions from
    0.0 to 1.0, where table entry `i` sits at `i / 255`. Blending each channel
    linearly between neighbouring stops gives back every entry to within
    `tolerance` (in 0-255 units). A straight table keeps its two ends; a bent
    one keeps a stop at each bend. Used to hand a table to a front end's own
    gradient editor (#180), where 256 stops would be unusable to edit.
    """
    table = np.asarray(lut, dtype=float)
    if table.shape != (256, 3):
        raise ValueError(f"expected a (256, 3) table, got shape {table.shape}")
    ends = [0]
    start = 0
    while start < 255:
        end = start + 1
        while end < 255:
            nxt = end + 1
            t = (np.arange(start, nxt + 1) - start) / (nxt - start)
            line = table[start] + t[:, None] * (table[nxt] - table[start])
            if np.abs(line - table[start : nxt + 1]).max() > tolerance:
                break
            end = nxt
        ends.append(end)
        start = end
    return [(i / 255.0, (int(table[i, 0]), int(table[i, 1]), int(table[i, 2]))) for i in ends]


def fitted_stops(lut: np.ndarray, count: int) -> list[tuple[float, tuple[int, int, int]]]:
    """`count` colour stops that redraw `lut` as closely as `count` can (#183).

    Like `gradient_stops`, but with the number of stops fixed rather than the
    tolerance: of every way to place `count` stops on the table's entries,
    both ends included, the one whose straight-line blend strays least from
    the table at its worst entry. For a ramp of hundreds of stops (QGIS's
    Turbo has 253) cut down to the handful a person can drag.
    """
    table = np.asarray(lut, dtype=float)
    if table.shape != (256, 3):
        raise ValueError(f"expected a (256, 3) table, got shape {table.shape}")
    if not 2 <= count <= 256:
        raise ValueError(f"count must be from 2 to 256, got {count}")
    n = 256
    # error[i, j]: the worst entry of a straight blend from entry i to entry j.
    error = np.full((n, n), np.inf)
    for i in range(n - 1):
        ends = np.arange(i + 1, n)
        span = np.arange(0, n - i)
        share = span[None, :] / (ends - i)[:, None]  # (end, entry) offsets
        inside = share <= 1.0
        line = table[i] + np.clip(share, 0.0, 1.0)[..., None] * (table[ends] - table[i])[:, None]
        off = np.abs(line - table[i:][None, :, :]).max(axis=2)
        error[i, ends] = np.where(inside, off, 0.0).max(axis=1)
    # Minimax over segment chains: best[s, j] is the least worst error of s
    # segments from entry 0 to entry j.
    best = np.full(n, np.inf)
    best[0] = 0.0
    came = np.zeros((count, n), dtype=int)
    for s in range(1, count):
        joined = np.maximum(best[:, None], error)  # (from, to)
        came[s] = np.argmin(joined, axis=0)
        best = joined[came[s], np.arange(n)]
    picks = [n - 1]
    for s in range(count - 1, 0, -1):
        picks.append(int(came[s, picks[-1]]))
    picks.reverse()
    rgb = np.rint(table).astype(int)
    return [(i / 255.0, (int(rgb[i, 0]), int(rgb[i, 1]), int(rgb[i, 2]))) for i in picks]


_RANGE_KINDS = ("minimum_maximum", "cumulative_cut", "std_dev")


def display_range(
    values: np.ndarray,
    kind: str,
    *,
    lower: float = 0.02,
    upper: float = 0.98,
    sd_factor: float = 2.0,
    max_samples: int | None = None,
) -> tuple[float, float] | None:
    """The colour range a GIS would compute for `values`, by one of its rules.

    `kind` is `"minimum_maximum"`, `"cumulative_cut"` (the `lower` and `upper`
    fractions of the values, e.g. 2 % and 98 %) or `"std_dev"` (the mean plus
    and minus `sd_factor` standard deviations): QGIS's three computed min/max
    settings, so a slice coloured with QGIS's own symbology can have its range
    worked out again on every new slice (#180). NaN and infinities are nodata.
    `max_samples` takes a strided subsample of a larger array, as QGIS's
    "Estimate" accuracy does; `None` uses every value. Returns `None` when
    there is no range to fit: no finite value, or all of them equal.
    """
    if kind not in _RANGE_KINDS:
        raise ValueError(f"unknown range kind {kind!r}; expected one of {_RANGE_KINDS}")
    flat = np.asarray(values, dtype=float).ravel()
    if max_samples is not None and flat.size > max_samples:
        flat = flat[:: int(math.ceil(flat.size / max_samples))]
    finite = flat[np.isfinite(flat)]
    if finite.size == 0:
        return None
    if kind == "minimum_maximum":
        lo, hi = float(finite.min()), float(finite.max())
    elif kind == "cumulative_cut":
        lo, hi = (float(v) for v in np.percentile(finite, [lower * 100.0, upper * 100.0]))
    else:
        mean, sd = float(finite.mean()), float(finite.std())
        lo, hi = mean - sd_factor * sd, mean + sd_factor * sd
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        return None
    return lo, hi


@dataclass(frozen=True)
class RangeHistogram:
    """A slice counted over a colour range (#239): `counts` per equal bin from
    the range's low end to its high end, and the shares (0–1) of the finite
    values that fall `below` and `above` it."""

    counts: np.ndarray
    below: float
    above: float


def range_histogram(
    values: np.ndarray, lo: float, hi: float, bins: int, *, finite: bool = False
) -> RangeHistogram:
    """Count `values` into `bins` equal bins from `lo` to `hi`, `hi` itself in
    the last, for the histogram drawn behind a colour ramp's stops (#239).

    NaN and infinities are nodata and are not counted, nor in either share.
    `finite=True` says `values` holds no nodata already, so they are not
    filtered again: a caller counting one slice over many ranges filters it
    once. No finite value, a range with no width or no bins: every count is
    0 and both shares are 0.
    """
    size = max(int(bins), 0)
    flat = np.asarray(values).ravel()
    if not finite:
        flat = flat[np.isfinite(flat)]
    if size == 0 or flat.size == 0 or not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        return RangeHistogram(np.zeros(size, dtype=np.int64), 0.0, 0.0)
    counts, _ = np.histogram(flat, bins=size, range=(float(lo), float(hi)))
    below = float(np.count_nonzero(flat < lo)) / flat.size
    above = float(np.count_nonzero(flat > hi)) / flat.size
    return RangeHistogram(counts.astype(np.int64), below, above)
