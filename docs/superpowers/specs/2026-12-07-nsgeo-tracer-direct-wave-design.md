# nsgeo tracer: say the apex is inside the direct wave — design (#297)

## Intent

On a 500 MHz pulseEKKO dataset converted to DZT, most boxes drawn around shallow
hyperbolas failed or put the hyperbola in the wrong place. The import is right and nothing
regressed: the failures sort by depth. A box around an apex in the first few nanoseconds must
take in the direct wave's ringing, which then rules the box. Its dominant period jumps, the
scan prefers a broad, nearly flat curve, the lobe window lands on the ringing, and the fit
comes out wrong or is refused with a misleading reason ("exceeds the speed of light", "too
flat", "no hyperbola").

The owner accepted the investigation's option E: when the box reaches into the direct wave,
the tracer says the apex is inside the direct wave and should be clicked by hand, instead
of returning a wrong fit. This improves the message, not the success rate.

## Goals, non-goals, anti-goals

- Goal: a box that reaches into the direct wave and cannot be traced gets one plain
  reason: the box's top is inside the direct wave; click the points by hand when the apex
  is inside it too, or draw the box's top lower when the apex is below it.
- Goal: a box there that traces a nearly flat curve is refused with that reason instead of
  returning the wrong fit.
- Non-goal: tracing around the ringing (that would change the success rate; a follow-up).
- Anti-goal: refusing a box that traces well today. Many shallow hyperbolas, with apexes
  1.2-3.3 ns below time zero, trace correctly today, so the rule must leave them alone.

## Where time zero and the direct wave come from

The tracer works on the line's own clock (`profile_dock._trace_box`, and the hand-fit test
the same way), so its 0 ns is:

- **with a Time zero step:** the step's zero, which is the direct wave's first break (0.2
  of its peak) or its zero crossing. The step crops the rows above it, so the record starts
  at 0 ns.
- **without one:** the header's zero (`rhf_position`). On the lines measured it lies within
  0.7 ns of the first break (native GSSI: 0.26-0.69 ns after it; the converted pulseEKKO
  files: 0.58 ns before it). Rows above it carry negative times.

The direct wave runs down from there. On the converted 500 MHz files its ringing lasts from
about 1 to 4 ns after the first break (about two periods). After background removal what is
left of it varies along the line. The tracer cannot see the raw direct wave (it gets the
processed data), so it measures the extent in **the box's own dominant period**, which it
already computes.

## Approaches

1. **The report's rule as written: refuse whenever the box's top lies within about two
   periods of 0 ns.** Measured on the three sites below, this refuses 65 of the 141 boxes
   that trace well today. Rejected: it fails the anti-goal.
2. **Refuse when the fit's apex time lies in the direct wave.** Good traces of shallow
   hyperbolas have their apexes 0.3-3.5 periods down, wrong traces 0.8-4.9. No threshold
   separates them. Rejected.
3. **Chosen: the box's top in the direct wave, and the trace fails or comes out flat.** When
   the box's top lies within 1.5 of the box's dominant periods of 0 ns, (a) any refusal from
   the trace itself is replaced by the direct-wave reason, and (b) a trace whose fit is
   faster than 0.2 m/ns is refused with it. The box-size refusals ("too small", "too big")
   are not replaced: they are about the box, not about what it holds. A box below the zone
   is traced exactly as today.

## Measurements behind the numbers (local only, nothing committed)

The hand-fit test's five boxes (10, 20, 35s, 50, 75 % margins) around every saved hand fit on
the two hand-fit sites (22 fits) and on a second dataset (19 fits): 205 boxes. "Good" means
apex within 4 traces and velocity 0.8-1.25 times the hand fit (the investigation's measure).

- **0.2 m/ns.** Every good trace, at any depth, is 0.166 m/ns or slower. Of the four wrong
  traces in the zone, three are 0.228 m/ns or faster (0.228, 0.286, 0.286). The fourth,
  0.163 m/ns (a 75 % box around a hyperbola 2.5 periods down), is slower than the fastest
  good trace, so no speed bar can refuse it without refusing a good one. Real ground does
  not reach 0.2 m/ns; the bistatic bias of a 0.23 m antenna separation, at its worst on the
  shallowest targets, reads about 28 % fast, which takes 0.13 to 0.166.
- **1.5 periods.** The rule refuses no good box at any zone width from 1.0 to 2.5 periods
  (the velocity condition sees to that). The width only decides which failing boxes get the
  new reason. From 1.25 to 1.5 it catches the three fast wrong fits and rewords 21
  refusals: those of every hyperbola whose apex lies in the ringing, and only one box whose
  hand apex is deeper
  (a 75 % box whose top reaches 2.24 ns on a native 350 MHz line, where the direct wave's
  pulse lasts about 5 ns, so the reason holds there too). At 2.0 it would also reword eight
  refusals of hyperbolas whose apex lies 2.5-3 periods down, where the reason is false.

## The change

`packages/nsgeo-core/src/nsgeo/hyperbola_trace.py` only:

- `_DIRECT_WAVE_PERIODS = 1.5`, `_DIRECT_WAVE_V_MAX_M_NS = 0.2`, and the reason
  `_IN_DIRECT_WAVE`, private like the module's other reasons (`_TOO_FLAT`); the panel
  shows the `ValueError`'s text.
- `trace_hyperbola` decides "in the direct wave" from the box's top and its period, before
  the scan; the scan onwards runs in a helper, and the reason is substituted around it.
  `_check_trust` returns the fit it already makes, so the velocity is checked without a
  second fit.

The panel already shows a `ValueError`'s text as the box note, so nothing in `nsgeo-qgis`
changes.

The reason, my call on wording: "The box's top is inside the direct wave near time zero,
where the tracer cannot follow a hyperbola. If the apex is inside it too, click its points
by hand; if the apex is lower, draw the box's top below the direct wave." It speaks of the
box, not the apex, because the zone is decided by the box's top: a tall box dragged from
0 ns down around a deep hyperbola falls in it too, and is traced once its top is drawn
lower (found in review). Deciding the zone by the scan's apex instead does not work: on the
failing boxes the scan's apex lies 1-4 periods down whatever the true apex.

## Tests

- Synthetic: a radargram with a strong, ringing direct wave that varies along the line, a
  shallow hyperbola (apex one period down) and a deeper one. The shallow box (its top at
  0 ns) gets the new reason; the deeper box still traces to the planted velocity.
- Synthetic: a 0.25 m/ns hyperbola, one period down with no direct wave, is refused with the
  new reason; the same hyperbola three periods down, its box's top two periods down, still
  traces at 0.25.
- Synthetic: a shallow 0.1 m/ns hyperbola with no direct wave, its box's top at 0 ns, still
  traces (the zone alone refuses nothing).
- A box-size refusal in the zone keeps its own reason.
- Hand-fit tests (local): outcomes unchanged. The changed boxes are refusals that stay
  refusals with the new reason.

## Left to the builder

The helper's name and shape; the test scenes' exact constants, provided each fails or
mis-traces today where the test expects the new reason.

## Follow-ups (not in #297)

- Tracing around the ringing (subtract a local direct-wave estimate, or start the scan
  below it) to raise the success rate on shallow hyperbolas.
- A shallow box that traces one lobe off with a plausible velocity (0.166 m/ns, 1.1 times
  the hand fit) is not caught, nor is the 0.163 m/ns wrong fit above, nor a deeper box
  whose scan takes gently dipping layers (0.244 m/ns, its top 1.77 periods down, outside
  the zone).
- A tall box from 0 ns down around a deep hyperbola is refused with this reason when it
  fails or is flat, where it was refused with another before. The ringing in such a box
  also raises its dominant period (about 4.9 ns against 3.0 ns for a tight box), which
  widens the zone. The reason tells the user to draw the top lower.
- A line recorded with its header zero far from the direct wave and no Time zero step puts
  the zone in the wrong place: such boxes get today's behaviour.
