# Tracer: say the apex is inside the direct wave — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A box whose top reaches into the direct wave, and whose trace fails or comes out flat, is refused with one plain reason: the box's top is inside the direct wave; click the points by hand, or draw the top lower (#297).

**Architecture:** `trace_hyperbola` decides "in the direct wave" from the box's top and the box's dominant period before the scan. It runs the scan onwards in a helper, replaces any refusal from it with the direct-wave reason when in the zone, and refuses a trace in the zone whose fit is faster than 0.2 m/ns. Core only; the panel shows the `ValueError` text unchanged.

**Tech Stack:** Python 3, numpy, pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-nsgeo-tracer-direct-wave-design.md`

## Global Constraints

- Only `packages/nsgeo-core/src/nsgeo/hyperbola_trace.py` and `packages/nsgeo-core/tests/test_hyperbola_trace.py` change.
- `_DIRECT_WAVE_PERIODS = 1.5`; `_DIRECT_WAVE_V_MAX_M_NS = 0.2`.
- `_IN_DIRECT_WAVE = "The box's top is inside the direct wave near time zero, where the tracer cannot follow a hyperbola. If the apex is inside it too, click its points by hand; if the apex is lower, draw the box's top below the direct wave."` (reworded after review from the first wording, which spoke of the apex) (private, like `_TOO_FLAT`; the tests match its text).
- The box-size refusals ("too small", "too big") keep their own text.
- No dataset name, path or number in code, tests or docs (privacy rule).

## Review Focus

1. A box whose top lies above 0 ns (negative times, a line with no Time zero step): it is in the zone. Pinned by the shallow direct-wave test drawing its box from a negative top.
2. A box below the zone is traced exactly as today, even with a fast fit. Pinned by `test_a_fast_hyperbola_below_the_direct_wave_still_traces`.
3. A box in the zone that traces a slow, real hyperbola is not refused. Pinned by `test_a_shallow_hyperbola_with_no_direct_wave_still_traces`.
4. A too-small box in the zone keeps its own reason. Pinned by `test_a_too_small_box_in_the_direct_wave_keeps_its_reason`.
5. The direct-wave refusal chains the original reason (`raise ... from exc`), so a debugger shows what failed underneath (the panel shows only the text). Checked in review, not by a test.

---

### Task 1: The direct-wave refusal

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/hyperbola_trace.py` (module docstring, constants, `_check_trust`, `trace_hyperbola`)
- Test: `packages/nsgeo-core/tests/test_hyperbola_trace.py`

**Interfaces:**
- Produces: `nsgeo.hyperbola_trace._IN_DIRECT_WAVE: str`; `_check_trust(...) -> HyperbolaFit` (was `None`).

- [ ] **Step 1: Write the failing tests** in `test_hyperbola_trace.py`, with a helper `_direct_wave_scene(seed)` that plants (240 traces, 200 samples, `REAL_NOISE_RATIO`) a 0.1 m/ns hyperbola at trace 60, t0 = `REAL_PERIOD_NS`, and one at trace 170, t0 = 6 periods, then adds a direct wave: `REAL_WAVELET` placed with its edge at 0, 2.5 periods, ... (three rings a period apart, each 0.6 of the last, alternating sign), 8 times a hyperbola's amplitude, scaled along the line by `1 + 0.5 sin(2 pi trace / 97)`.
  - `test_a_shallow_box_in_the_direct_wave_says_so` (seeds 1-3): `TraceBox(30, 90, -1.0, 4 * P)` raises `ValueError` matching `IN_DIRECT_WAVE` exactly.
  - `test_a_deeper_box_beside_the_direct_wave_still_traces`: `TraceBox(140, 200, 4.5 * P, 9 * P)` on the same scene fits within 2 sigma of 0.1.
  - `test_a_flat_trace_in_the_direct_wave_is_refused`: no direct wave, a 0.25 m/ns hyperbola at trace 60, t0 = P; `TraceBox(20, 100, 0.0, 3 * P)` raises `IN_DIRECT_WAVE`.
  - `test_a_fast_hyperbola_below_the_direct_wave_still_traces`: a 0.25 m/ns hyperbola at trace 120, t0 = 3 P; `TraceBox(30, 210, 2 * P, 6 * P)` fits within 2 sigma of 0.25.
  - `test_a_shallow_hyperbola_with_no_direct_wave_still_traces`: 0.1 m/ns at trace 60, t0 = P, box `(30, 90, 0.0, 4 * P)`: within 2 sigma of 0.1.
  - `test_a_too_small_box_in_the_direct_wave_keeps_its_reason`: `TraceBox(60, 64, 0.0, 4 * P)` raises the "too small" reason.

- [ ] **Step 2: Run them; the direct-wave ones fail**

Run: `python -m pytest packages/nsgeo-core/tests/test_hyperbola_trace.py -k "direct_wave or flat_trace or fast_hyperbola or no_direct_wave" -v`
Expected: the shallow and flat tests FAIL (another refusal / a 0.25 fit), the rest pass.

- [ ] **Step 3: Implement**

In `trace_hyperbola`, after `period` is computed: `in_direct_wave = top < _DIRECT_WAVE_PERIODS * period`. Move the code from the row-mean image to the return into `_trace_in_box(box_data, box_times, x_box, dt, period, tr0, max_dots) -> tuple[list[tuple[int, float]], float]` (dots, the fit's v from `_check_trust`). Around it: a `ValueError` in the zone re-raises as `ValueError(_IN_DIRECT_WAVE)` from the original; a v above `_DIRECT_WAVE_V_MAX_M_NS` in the zone raises it too. Comment the constants with the spec's measurements; add a module-docstring paragraph.

- [ ] **Step 4: Run the whole tracer suite**

Run: `python -m pytest packages/nsgeo-core/tests/test_hyperbola_trace.py -v`
Expected: all PASS.

- [ ] **Step 5: Hand-fit tests and the local measurement**

Link `packages/nsgeo-core/tests/data/local` to the main checkout's local data for the run (gitignored; remove it after), with the site paths reachable. Run `test_hyperbola_trace_hand_fits.py`: same pass/xfail/skip counts as on origin/main. Rerun the harness on the branch and compare with the before records: no good box lost; the changed boxes are the 3 wrong fits and the 21 reworded refusals.

- [ ] **Step 6: Commit**

```bash
git add packages/nsgeo-core/src/nsgeo/hyperbola_trace.py packages/nsgeo-core/tests/test_hyperbola_trace.py
git commit -m "fix(tracer): say the apex is inside the direct wave instead of returning a wrong fit (#297)"
```
