"""The hyperbola tracer, against hyperbolas planted with the real lines' wavelet."""

from __future__ import annotations

import numpy as np
import pytest
from nsgeo import hyperbola_trace as ht
from nsgeo.hyperbola_trace import TraceBox, trace_hyperbola
from nsgeo.velocity_fit import fit_hyperbola

from tests.planted import (
    REAL_DT_NS,
    REAL_DX_M,
    REAL_NOISE_RATIO,
    REAL_PERIOD_NS,
    REAL_WAVELET,
    Planted,
    leg_fade_width,
    plant,
    real_layers,
    ricker,
    wavelet_at,
    wavelet_edge_ns,
    wavelet_precursor_ns,
)

N_TRACES = 200
N_SAMPLES = 200
NO_HYPERBOLA = r"^No hyperbola was found in the box\.$"
TOO_FLAT = (
    r"^The traced points are too flat to give a velocity: draw the box further down the "
    r"hyperbola's legs\.$"
)
TOO_FEW = r"^Too few points were left after cleaning \(\d+\); a fit needs at least 4\.$"


def _scene(hyperbolas, *, distance_m=None, seed=1, **kw):
    return plant(
        N_TRACES,
        N_SAMPLES,
        hyperbolas,
        noise_ratio=REAL_NOISE_RATIO,
        seed=seed,
        distance_m=distance_m,
        **kw,
    )


def _fit(dots, distance_m):
    traces = np.array([d[0] for d in dots])
    times = np.array([d[1] for d in dots])
    return fit_hyperbola(distance_m[traces], times, float(distance_m[traces[0]]))


def _within_2_sigma(fit, truth):
    return abs(fit.v_m_ns - truth) <= 2 * fit.v_stderr_m_ns


def test_a_planted_hyperbola_is_traced_to_its_velocity():
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    assert _within_2_sigma(_fit(dots, x), 0.07)


def test_the_planted_edge_is_the_zero_crossing_into_the_first_strong_lobe():
    # A Ricker's side lobes are 0.45 of its peak, so its first strong lobe is
    # the main one, which starts P / (pi sqrt 2) before the centre.
    lags = np.arange(-20, 21) * REAL_DT_NS
    edge = wavelet_edge_ns(ricker(lags, 3.0))
    assert edge == pytest.approx(20 * REAL_DT_NS - 3.0 / (np.pi * np.sqrt(2.0)), abs=1e-4)
    # REAL_WAVELET's first strong lobe is the -0.69 one after the 0.21 precursor.
    edge, ahead = wavelet_edge_ns(REAL_WAVELET), wavelet_precursor_ns(REAL_WAVELET)
    precursor = wavelet_at(np.linspace(ahead + 0.01, edge - 0.01, 50))
    strong = wavelet_at(np.linspace(edge + 0.01, edge + 1.3, 50))
    assert 0.15 < np.abs(precursor).max() < 0.5 <= np.abs(strong).max()
    assert precursor.min() >= 0.0 >= strong.max()
    # plant puts that crossing on t(x): here the apex's, at t0.
    data, t, _ = plant(3, 200, [Planted(1, 15.0, 0.07)], noise_ratio=0.0, seed=0)
    trace = data[:, 1]
    j = int(np.flatnonzero((trace[:-1] > 0.0) & (trace[1:] <= 0.0) & (t[1:] > 14.0))[0]) + 1
    crossing = t[j - 1] + trace[j - 1] / (trace[j - 1] - trace[j]) * REAL_DT_NS
    assert crossing == pytest.approx(15.0, abs=0.02)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_edge_is_the_zero_crossing_into_the_first_strong_lobe(seed):
    # REAL_WAVELET has a faint precursor (0.21 of its peak) ahead of its first
    # strong lobe (0.69). The edge is the zero crossing into that lobe, which
    # plant puts on t(x), and never the precursor's (#140, spec §4.2).
    data, t, x = _scene([Planted(100, 15.0, 0.07)], seed=seed)
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    traces = np.array([d[0] for d in dots])
    times = np.array([d[1] for d in dots])
    truth = np.sqrt(15.0**2 + 4.0 * (x[traces] - x[100]) ** 2 / 0.07**2)
    precursor = truth - (wavelet_edge_ns() - wavelet_precursor_ns())
    assert np.abs(times - truth).max() <= REAL_DT_NS
    assert (np.abs(times - truth) < np.abs(times - precursor)).all()


def test_at_most_ten_dots_and_the_apex_nearest_first():
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    assert 4 <= len(dots) <= 10
    traces = [d[0] for d in dots]
    assert abs(traces[0] - 100) == min(abs(k - 100) for k in traces)
    assert traces[1:] == sorted(traces[1:])


def test_the_stronger_of_two_hyperbolas_is_traced():
    data, t, x = _scene([Planted(80, 15.0, 0.07), Planted(120, 15.0, 0.07, amplitude=0.4)])
    dots = trace_hyperbola(data, t, x, TraceBox(50, 150, 10.0, 30.0))
    fit = _fit(dots, x)
    assert abs(fit.apex_x_m / REAL_DX_M - 80) <= 3


def test_a_fading_leg_drops_the_faded_traces():
    data, t, x = _scene([Planted(100, 15.0, 0.07, fade_from_trace=25)])
    dots = trace_hyperbola(data, t, x, TraceBox(40, 160, 10.0, 35.0))
    assert all(abs(d[0] - 100) <= 35 for d in dots)
    # Not 2 sigma: at the planted noise sigma is about 0.1%, and the end dots,
    # read where the leg has faded to the floor, carry about five times the
    # apex's crossing noise. Over 100 seeds 2 sigma misses on 34, each time by
    # under 0.35% (this seed: 0.31% against a sigma of 0.15%).
    assert _fit(dots, x).v_m_ns == pytest.approx(0.07, rel=0.01)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "a known limit (spec §14): a fading leg on ground with flat layers keeps a few "
        "dots past its end"
    ),
)
def test_a_fading_leg_among_layers_drops_the_faded_traces():
    # The layers' lobes on the raw box reach 0.2-0.3 of the band's, above the
    # faint floor, so the dots run on along them past the leg's end (to 54
    # traces) and the velocity comes out 1.7-1.9% slow at about 3.5 sigma.
    # Judging the floor on the box with its row means removed ends the dots at
    # 27-33 traces, but moves real hand-fit results past their rules (#140).
    data, t, x = _scene(
        [Planted(100, 15.0, 0.07, fade_from_trace=25)],
        layers=real_layers(N_SAMPLES, 0.25 * REAL_PERIOD_NS),
    )
    dots = trace_hyperbola(data, t, x, TraceBox(40, 160, 10.0, 35.0))
    assert all(abs(d[0] - 100) <= 35 for d in dots)


@pytest.mark.parametrize("seed", range(1, 7))
def test_a_tight_box_among_layers_never_traces_the_layers(seed):
    # The box's bottom is 0.8 ns below a deep apex whose legs fade into flat
    # layers. With 24 coarse apexes 5.9 traces apart, the scan took a curve
    # through the layers on seeds 3 and 6: the dots landed on layer crossings
    # in two clusters a period apart and fit 0.17 m/ns for 0.07, with the apex
    # inside them and a moveout of about a period, so neither trust check
    # refused it (#140). With the apexes 4 traces apart the scan settles on
    # the hyperbola, whose top in this box is too flat to give a velocity: of
    # 375 boxes around this one over five seeds, 15 traced the layers before
    # and none now.
    data, t, x = _deep_scene(seed=seed, layered=True)
    try:
        dots = trace_hyperbola(data, t, x, TraceBox(30, 170, 27.0, 30.8))
    except ValueError:
        return
    assert _within_2_sigma(_fit(dots, x), 0.07)


@pytest.mark.parametrize(
    "box",
    [TraceBox(98, 160, 10.0, 35.0), TraceBox(100, 160, 10.0, 35.0), TraceBox(40, 160, 10.0, 25.0)],
    ids=["apex-and-one-leg", "apex-on-the-box-side", "bottom-cuts-both-legs"],
)
def test_a_leg_cut_off_by_the_box_is_traced_from_the_part_inside(box):
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    dots = trace_hyperbola(data, t, x, box)
    assert _within_2_sigma(_fit(dots, x), 0.07)
    assert all(box.top_ns <= d[1] <= box.bottom_ns for d in dots)


@pytest.mark.parametrize("half_traces", [100, 150])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_wide_box_around_a_plain_hyperbola_is_traced_to_its_velocity(half_traces, seed):
    # A box far wider than the hyperbola's flat top, its legs running out of
    # the bottom. The scan's coarse round put its 24 apexes 8.7 and 13 traces
    # apart here, took a curve off the hyperbola, and could not walk back to
    # it: the +-100 box refused ("No hyperbola", only one leg's dots kept) and
    # the +-150 box gave 7.5% slow at 16 sigma (#140).
    data, t, x = plant(
        400, 300, [Planted(200, 15.0, 0.07)], noise_ratio=REAL_NOISE_RATIO, seed=seed
    )
    dots = trace_hyperbola(data, t, x, TraceBox(200 - half_traces, 200 + half_traces, 5.0, 45.0))
    fit = _fit(dots, x)
    # Both legs, out to where they leave the box's bottom (88 traces).
    assert min(d[0] for d in dots) <= 200 - 80 and max(d[0] for d in dots) >= 200 + 80
    # Ten dots along a perfect hyperbola this long give a sigma of about
    # 0.01%, under the 0.01-0.03% the crossings' sampling leaves (the same
    # dots off the box's edge show it in a +-40 box, where sigma is 0.04%).
    assert abs(fit.v_m_ns - 0.07) <= max(2 * fit.v_stderr_m_ns, 0.001 * 0.07)


def test_a_planted_hyperbola_at_five_times_the_noise_is_still_traced():
    data, t, x = plant(
        N_TRACES,
        N_SAMPLES,
        [Planted(100, 15.0, 0.07)],
        noise_ratio=5 * REAL_NOISE_RATIO,
        seed=1,
    )
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    assert _within_2_sigma(_fit(dots, x), 0.07)


def test_too_few_surviving_edges_gives_the_cleaning_message_not_the_fits(monkeypatch):
    # Only the traces near the apex stand above the faded legs, a handful.
    data, t, x = _scene([Planted(100, 15.0, 0.07, fade_from_trace=0)])
    monkeypatch.setattr(ht, "MIN_DOTS", 40)
    with pytest.raises(
        ValueError,
        match=r"Too few points were left after cleaning \(\d+\); a fit needs at least 40\.",
    ):
        trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))


def test_one_to_three_strong_edges_give_the_cleaning_message_not_the_fits():
    # A box only as wide as the flat top of a hyperbola whose legs fade at
    # once leaves three strong edges. When edges were counted only after the
    # first fit, these three reached fit_hyperbola, and its own refusal
    # ("Searching for the apex ... Click another point.") came back instead.
    data, t, x = _scene([Planted(100, 15.0, 0.07, fade_from_trace=0)])
    with pytest.raises(ValueError, match=TOO_FEW.replace(r"\d+", "3")):
        trace_hyperbola(data, t, x, TraceBox(96, 104, 10.0, 30.0))


def test_thinning_never_repeats_a_trace():
    # Among layers the cleaning leaves gaps between the surviving edges, so
    # two evenly spaced targets can share a nearest survivor. Each target
    # takes the nearest one not already taken: max_dots different traces come
    # back from the 58 survivors. Taking the nearest for each and dropping the
    # repeats returned 34.
    data, t, x = _layered_scene(15.0, 0.07, 25, 0.625, seed=1)
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 13.0, 24.0), max_dots=40)
    assert len({d[0] for d in dots}) == len(dots) == 40


def test_a_box_top_cutting_into_the_band_does_not_shift_the_fit():
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    box = TraceBox(60, 140, 15.3, 30.0)
    try:
        dots = trace_hyperbola(data, t, x, box)
    except ValueError:
        return  # a refusal is acceptable; a silently shifted fit is not
    assert _within_2_sigma(_fit(dots, x), 0.07)


def test_noise_alone_is_no_hyperbola():
    data, t, x = _scene([])
    # Spec §10: noise only gives "no hyperbola", not "too faint".
    with pytest.raises(ValueError, match=NO_HYPERBOLA):
        trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))


@pytest.mark.parametrize("dip_ns_m", [3.0, 5.0, 8.0, 12.0])
def test_a_dipping_reflector_alone_is_no_hyperbola(dip_ns_m):
    # A straight reflector has no apex. Its dots fit a hyperbola whose apex
    # lies outside them, on the fit's apex search bound, and traced at
    # 0.06-0.25 m/ns with a sigma of 1-3% before the fit was checked (#140).
    # At 12 ns/m the reflector crosses only the box's first 20 traces: the
    # scan's apex sits at the box's side, and the lobe chosen on the traces
    # near it leaves three dots, too few to fit, which is also a refusal.
    reason = NO_HYPERBOLA if dip_ns_m < 12.0 else f"{NO_HYPERBOLA}|{TOO_FEW}"
    data, t, x = _scene([], dipping=[(14.0, dip_ns_m, 1.0)])
    with pytest.raises(ValueError, match=reason):
        trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))


@pytest.mark.parametrize(
    ("edge_ns", "dip_ns_m"), [(14.0, 3.0), (14.0, 5.0), (24.0, -5.0), (14.0, 8.0), (14.0, 12.0)]
)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_dipping_reflector_across_a_hyperbola_never_gives_its_slope(edge_ns, dip_ns_m, seed):
    # A reflector as strong as the hyperbola crosses it. Where the scan takes
    # the reflector, its slope traced as a velocity (0.17-0.25 m/ns at 3-5
    # ns/m); now the box refuses. Where it takes the hyperbola, the velocity
    # is the hyperbola's.
    data, t, x = _scene([Planted(100, 15.0, 0.07)], dipping=[(edge_ns, dip_ns_m, 1.0)], seed=seed)
    try:
        dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    except ValueError:
        return
    assert _within_2_sigma(_fit(dots, x), 0.07)


def _deep_scene(seed, layered):
    layers = real_layers(N_SAMPLES, 0.5 * REAL_PERIOD_NS) if layered else None
    fade = leg_fade_width(30 * REAL_DX_M) if layered else None
    return _scene([Planted(100, 30.0, 0.07, leg_fade_m=fade)], seed=seed, layers=layers)


@pytest.mark.parametrize("layered", [False, True], ids=["plain", "layered"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_only_the_top_of_a_deep_hyperbola_is_too_flat(layered, seed):
    # The box's bottom is 0.6 ns below the apex, so the dots' moveout is a
    # fifth to a quarter of a period: inside the window that holds each dot to
    # the lobe, so their curvature is not resolved. Among layers such dots gave
    # 0.049-0.050 m/ns for 0.07, with a sigma of 5% (#140).
    data, t, x = _deep_scene(seed, layered)
    with pytest.raises(ValueError, match=TOO_FLAT):
        trace_hyperbola(data, t, x, TraceBox(30, 170, 27.0, 30.6))


@pytest.mark.parametrize("layered", [False, True], ids=["plain", "layered"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_same_deep_hyperbola_boxed_down_its_legs_is_traced(layered, seed):
    data, t, x = _deep_scene(seed, layered)
    dots = trace_hyperbola(data, t, x, TraceBox(30, 170, 27.0, 38.0))
    assert _within_2_sigma(_fit(dots, x), 0.07)


def test_a_tiny_box_is_refused():
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    with pytest.raises(ValueError, match="The box is too small to hold a hyperbola"):
        trace_hyperbola(data, t, x, TraceBox(100, 102, 10.0, 30.0))


def test_a_box_over_the_cell_limit_is_refused(monkeypatch):
    monkeypatch.setattr(ht, "MAX_BOX_CELLS", 100)
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    with pytest.raises(ValueError, match=r"too big to trace quickly \(81 traces by 20 ns\)"):
        trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))


def test_uneven_trace_spacing_is_respected():
    rng = np.random.default_rng(5)
    steps = REAL_DX_M * (1.0 + rng.uniform(-0.3, 0.3, N_TRACES))
    x = np.concatenate([[0.0], np.cumsum(steps[1:])])
    data, t, x = _scene([Planted(100, 15.0, 0.07)], distance_m=x)
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    assert _within_2_sigma(_fit(dots, x), 0.07)


def test_a_line_recorded_backwards_is_traced():
    # A line laid out against its grid's direction has distance falling with
    # trace (#140: every saved fit on such a line was refused).
    x = (N_TRACES - 1 - np.arange(N_TRACES)) * REAL_DX_M
    data, t, x = _scene([Planted(100, 15.0, 0.07)], distance_m=x)
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    assert _within_2_sigma(_fit(dots, x), 0.07)


def _layered_scene(t0_ns, v_m_ns, half_traces, layer_phase, seed):
    # As on the real lines (#140): layers a period apart at REAL_LAYER_RATIO
    # of the apex, legs fading to REAL_LEG_FADE at the last dot a person would
    # click, half_traces either side of the apex.
    fade = leg_fade_width(half_traces * REAL_DX_M)
    return plant(
        N_TRACES,
        N_SAMPLES,
        [Planted(100, t0_ns, v_m_ns, leg_fade_m=fade)],
        noise_ratio=REAL_NOISE_RATIO,
        seed=seed,
        layers=real_layers(N_SAMPLES, layer_phase * REAL_PERIOD_NS),
    )


@pytest.mark.parametrize(
    ("t0_ns", "v_m_ns", "half_traces", "layer_phase", "box"),
    [
        (15.0, 0.07, 25, 0.75, TraceBox(65, 135, 13.0, 21.2)),
        (25.0, 0.078, 27, 0.375, TraceBox(62, 137, 23.0, 29.5)),
    ],
    ids=["15ns", "25ns"],
)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_hyperbola_among_layers_is_traced_to_its_velocity(
    t0_ns, v_m_ns, half_traces, layer_phase, box, seed
):
    # The box is drawn close around the dots a person would click (their
    # extent + 20%, at least 5 traces and 2 ns), as the hand-fit tests do.
    # A scan score blind to phase took a steep curve through the bright apex,
    # and the edge windows around it read the layers (#140).
    data, t, x = _layered_scene(t0_ns, v_m_ns, half_traces, layer_phase, seed)
    dots = trace_hyperbola(data, t, x, box)
    assert _within_2_sigma(_fit(dots, x), v_m_ns)
    assert max(d[0] for d in dots) - min(d[0] for d in dots) >= half_traces


@pytest.mark.parametrize("seed", range(20))
def test_no_dot_jumps_a_lobe(seed):
    # The legs fade into layers as strong as the real ones, which cross them.
    # On a real line, dots on one leg jumped down a level: a window reaching
    # further below the expected crossing than above it took the next lobe
    # down (#140, the author: "a little noisy"). The next crossing into a lobe
    # of the same sign is a whole period away, so a dot within a quarter period
    # of the planted edge (plant puts it on t(x)) is on the planted lobe. The
    # fit through the dots would not do: any lobe, kept by every dot, fits.
    data, t, x = _layered_scene(15.0, 0.07, 25, 0.625, seed)
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 13.0, 24.0))
    traces = np.array([d[0] for d in dots])
    times = np.array([d[1] for d in dots])
    truth = np.sqrt(15.0**2 + 4.0 * (x[traces] - x[100]) ** 2 / 0.07**2)
    assert np.abs(times - truth).max() <= REAL_PERIOD_NS / 4


@pytest.mark.parametrize("seed", range(20))
def test_a_precursor_growing_down_the_legs_does_not_lift_the_dots(seed):
    # The legs fade into layers as strong as the real ones, so the lobe ahead
    # of the band grows against the band's main lobe down the legs: from about
    # 0.2 at the apex to past 0.5 near the box's ends, as on the real lines
    # (0.25 at the apex, 0.51 at the last clicked dot, 0.75 beyond). Taking the
    # crossing anywhere within a quarter period of where the lobe is expected
    # followed the layers there, and the dots floated off the band (#140).
    # Locked to a narrow window around the lobe's expected crossing (spec
    # §4.2), they stay on the planted edge.
    data, t, x = _layered_scene(15.0, 0.07, 25, 0.25, seed)
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 13.0, 24.0))
    traces = np.array([d[0] for d in dots])
    times = np.array([d[1] for d in dots])
    truth = np.sqrt(15.0**2 + 4.0 * (x[traces] - x[100]) ** 2 / 0.07**2)
    assert np.abs(times - truth).max() <= REAL_PERIOD_NS / 8
    assert _within_2_sigma(_fit(dots, x), 0.07)


def _growing_precursor_scene(seed):
    # On the real lines the lobe ahead of the band grows against the band's
    # peak down the legs: about 0.25 at the apex, 0.5 at the last clicked dot
    # and 0.75 beyond (#140). Here the legs fade as the real ones do, over flat
    # layers half a period out of step, and a half-sine over the precursor's
    # span (it ends at the edge, so the planted crossing stays on t(x)) takes
    # the lobe ahead from 0.3 of the peak at the apex to 0.7 at the last dot a
    # person would click (25 traces out) and towards 0.9 beyond.
    data, t, x = _layered_scene(15.0, 0.07, 25, 0.5, seed)
    out = (x - x[100]) / (25 * REAL_DX_M)
    ratio = 0.3 + 0.6 * (1.0 - np.exp(-np.log(3.0) * out**2))
    fade = np.exp(-0.5 * ((x - x[100]) / leg_fade_width(25 * REAL_DX_M)) ** 2)
    span = wavelet_edge_ns() - wavelet_precursor_ns()
    edge = np.sqrt(15.0**2 + 4.0 * (x - x[100]) ** 2 / 0.07**2)
    tau = np.clip(t[:, None] - (edge[None, :] - span), 0.0, None)
    lobe = np.where(tau <= span, np.sin(np.pi * np.minimum(tau, span) / span), 0.0)
    return data + (fade * (ratio - 0.21))[None, :] * lobe, t, x


@pytest.mark.parametrize("seed", range(1, 6))
def test_a_box_twice_as_big_takes_the_same_lobe(seed):
    # The lobe was chosen on the stack of every trace in the box, so how much
    # of the legs a box held decided it: on the real lines a box 1.4-2.5 times
    # the hyperbola's extent took the lobe ahead (its stack ratio crossing 0.5)
    # and moved v by 8-13% at a sigma of 1-2% (#140). Here the box drawn close
    # around the dots a person would click took the lobe ahead, 1.4 ns up, and
    # the box twice its size the planted one. The lobe is now chosen on the
    # stack of the traces near the apex, which both boxes hold.
    data, t, x = _growing_precursor_scene(seed)
    fits = []
    for box in (TraceBox(70, 130, 13.0, 21.5), TraceBox(40, 160, 12.0, 30.0)):
        dots = trace_hyperbola(data, t, x, box)
        traces = np.array([d[0] for d in dots])
        times = np.array([d[1] for d in dots])
        truth = np.sqrt(15.0**2 + 4.0 * (x[traces] - x[100]) ** 2 / 0.07**2)
        assert np.abs(times - truth).max() <= REAL_PERIOD_NS / 4  # the planted lobe
        fits.append(_fit(dots, x))
    tight, big = fits
    assert abs(tight.v_m_ns - big.v_m_ns) <= 2 * np.hypot(tight.v_stderr_m_ns, big.v_stderr_m_ns)


def test_a_layer_half_a_period_after_the_apex_edge_gives_the_velocity():
    # The phase the xfail below once held: with the lobe chosen near the apex
    # this layer now reads 0.9% fast, inside 2 sigma.
    data, t, x = _layered_scene(20.0, 0.08, 30, 0.5, seed=1)
    dots = trace_hyperbola(data, t, x, TraceBox(58, 142, 18.0, 25.6))
    assert _within_2_sigma(_fit(dots, x), 0.08)


@pytest.mark.xfail(
    strict=True,
    reason="a flat layer through the apex's own edge shifts the edges there; a known limit",
)
def test_a_layer_through_the_apex_edge_still_gives_the_velocity():
    # The layer's onset falls 0.15 ns after the apex's: across the flat top
    # the two wavelets add, the edges there come out late, and the cleaning
    # keeps them over the true legs (2.2% fast). With the lobe chosen near the
    # apex, a layer 0.35 ns after it no longer does (0.9%, inside 2 sigma), but
    # over layers 0.15-0.55 ns after it, 10 of 30 planted boxes still read
    # 1.5-2.3% fast outside 2 sigma.
    data, t, x = _layered_scene(20.0, 0.08, 30, 0.4375, seed=1)
    dots = trace_hyperbola(data, t, x, TraceBox(58, 142, 18.0, 25.6))
    assert _within_2_sigma(_fit(dots, x), 0.08)


def test_a_backwards_box_is_normalised():
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    forward = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0))
    backward = trace_hyperbola(data, t, x, TraceBox(140, 60, 30.0, 10.0))
    assert forward == backward


def test_a_few_survivors_are_all_returned_not_just_the_apex():
    # Fewer cleaned edges than max_dots must all come back (once returned only
    # the apex). A box only as wide as the flat top no longer serves: the scan
    # cannot place a curve in nine traces, and the window takes no crossing
    # far from it.
    data, t, x = _scene([Planted(100, 15.0, 0.07)])
    dots = trace_hyperbola(data, t, x, TraceBox(60, 140, 10.0, 30.0), max_dots=1000)
    assert len(dots) > ht.MAX_DOTS
    assert len({d[0] for d in dots}) == len(dots)


# ---- the direct wave (#297) ------------------------------------------------
# A box around an apex in the first period or two below time zero takes in the
# direct wave's ringing, which then rules the box: the scan prefers a broad,
# nearly flat curve and the fit comes out wrong or is refused for another
# reason. Such a box is refused with one plain reason instead.

P = REAL_PERIOD_NS
IN_DIRECT_WAVE = (
    r"^The box's top is inside the direct wave near time zero, where the tracer cannot "
    r"follow a hyperbola\. If the apex is inside it too, click its points by hand; if the "
    r"apex is lower, draw the box's top below the direct wave\.$"
)


def _direct_wave_scene(hyperbolas, *, seed=1, direct_wave=8.0):
    """240 traces: ``hyperbolas`` under a direct wave ``direct_wave`` times a
    hyperbola's amplitude, edge at 0 ns, ringing three times a period apart
    (each 0.6 of the last, alternating sign), its amplitude varying slowly
    along the line, as background removal leaves it."""
    data, t, x = plant(240, N_SAMPLES, hyperbolas, noise_ratio=REAL_NOISE_RATIO, seed=seed)
    edge = wavelet_edge_ns(REAL_WAVELET)
    along = 1.0 + 0.5 * np.sin(2.0 * np.pi * np.arange(data.shape[1]) / 97.0)
    for k in range(3):
        ring = (-0.6) ** k * wavelet_at(t - (k * P - edge), REAL_WAVELET)
        data += direct_wave * ring[:, None] * along[None, :]
    return data, t, x


def _shallow_and_deep(seed=1):
    return _direct_wave_scene([Planted(60, P, 0.1), Planted(170, 6.0 * P, 0.1)], seed=seed)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_shallow_box_in_the_direct_wave_says_so(seed):
    # Today the ringing gives a fit far faster than light (11-78 m/ns), refused
    # as "exceeds the speed of light". The box's top lies above 0 ns, as on a
    # line with no Time zero step: still in the direct wave.
    data, t, x = _shallow_and_deep(seed)
    with pytest.raises(ValueError, match=IN_DIRECT_WAVE):
        trace_hyperbola(data, t, x, TraceBox(30, 90, -1.0, 4.0 * P))


def test_a_box_whose_top_lies_just_below_time_zero_is_in_the_direct_wave():
    # Most boxes on a line with a Time zero step start a little below 0 ns.
    # Today this one is refused as too faint.
    data, t, x = _shallow_and_deep()
    with pytest.raises(ValueError, match=IN_DIRECT_WAVE):
        trace_hyperbola(data, t, x, TraceBox(30, 90, 0.5 * P, 4.0 * P))


def test_a_deeper_box_beside_the_direct_wave_still_traces():
    data, t, x = _shallow_and_deep()
    dots = trace_hyperbola(data, t, x, TraceBox(140, 200, 4.5 * P, 9.0 * P))
    assert _within_2_sigma(_fit(dots, x), 0.1)


def test_a_flat_trace_in_the_direct_wave_is_refused():
    # No real ground is as fast as 0.25 m/ns; in the direct wave a fit that
    # fast is the ringing's broad curve, not a hyperbola. Today it traces.
    data, t, x = _direct_wave_scene([Planted(60, P, 0.25)], direct_wave=0.0)
    with pytest.raises(ValueError, match=IN_DIRECT_WAVE):
        trace_hyperbola(data, t, x, TraceBox(20, 100, 0.0, 3.0 * P))


def test_a_fast_hyperbola_below_the_direct_wave_still_traces():
    # The box's top two periods down is below the direct wave: traced as before.
    data, t, x = _direct_wave_scene([Planted(120, 3.0 * P, 0.25)], direct_wave=0.0)
    dots = trace_hyperbola(data, t, x, TraceBox(30, 210, 2.0 * P, 6.0 * P))
    assert _within_2_sigma(_fit(dots, x), 0.25)


def test_a_shallow_hyperbola_with_no_direct_wave_still_traces():
    # A box reaching time zero is refused only when its trace fails or is flat.
    data, t, x = _direct_wave_scene([Planted(60, P, 0.1)], direct_wave=0.0)
    dots = trace_hyperbola(data, t, x, TraceBox(30, 90, 0.0, 4.0 * P))
    # Clean enough that the fit's sigma is 0.06% of v: a 2% band, not 2 sigma.
    assert _fit(dots, x).v_m_ns == pytest.approx(0.1, rel=0.02)


def test_a_too_small_box_in_the_direct_wave_keeps_its_reason():
    data, t, x = _shallow_and_deep()
    with pytest.raises(ValueError, match="The box is too small to hold a hyperbola"):
        trace_hyperbola(data, t, x, TraceBox(60, 64, 0.0, 4.0 * P))
