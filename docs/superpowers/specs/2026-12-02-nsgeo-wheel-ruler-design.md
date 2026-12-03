# The wheel as the ruler: GPS lines measure velocity and migrate by the wheel

Status: designed with the author in chat, 2026-12-02. Branch `nsgeo-m17c-wheel-ruler`, worktree
`.worktrees/nsgeo-m17c-wheel-ruler`, from origin/main 1f43136a (#261 merged).

Issue: #262. Proposed name: **M17c Plan D**. It follows Plan C (Trim traces, #261), which it builds on
(`core/model/gate.py`, the "wheel with carries" axis). M17c Plan B (shared rulers and Measure for GPS
lines) is still to write and is independent of this.

Paths below are under `packages/nsgeo-qgis/nsgeo_qgis/` (written `qgis/`) or
`packages/nsgeo-core/src/nsgeo/` (written `core/`).

## 1. Why

On GPS lines, every measurement along the line uses the GPS distance today. Where the GPS lags, that
distance is wrong over metres at a time, and the numbers drawn from it misrepresent the data.

Found at the Trim traces walkthrough (check T24). On one line of the second GPS survey, a hyperbola just
after a doubtful gap fits at **0.03 m/ns**; hyperbolas elsewhere on the site fit above 0.1 m/ns. Around
it the fixes are up to 161 traces apart (usually 37–46 on these surveys), and the GPS covers 0.40–0.55 of
the wheel's distance between them. The whole line is 26.8 m by GPS and 29.0 m by the wheel. A fit's
velocity scales with the spacing, so a squeeze to 0.4 reads 0.4 of the real velocity. Even spacing reads
the same, because the fit always measures with the GPS distance.

How far it reaches today:
- **Velocity fits** (the dots and Apply), the **velocity-box tracer**, and the curves drawn for them use
  `Line.distance_along()` (`qgis/ui/profile_dock.py` `_velocity_axis`).
- **Saved fits** keep their clicked traces but store the velocity already measured with the GPS, and are
  measured again only when time zero changes or a point is trimmed (`core/velocity_fit.py`
  `fit_at_zero`).
- **Applied velocities** are copied numbers (`core/velocity_source.py`). Applied to a grid, a GPS fit sets
  the depths of that grid's slices, cuts and ParaView export.
- **Migration** of a GPS line on True distance runs at GPS spacing (`core/model/gate.py` passes
  `distance_along()` as `trace_x_m`; `core/processing/migration.py` resamples it to an even grid).

The wheel triggers every trace, so over the metre or two a hyperbola spans it is a better ruler than
straight lines drawn between GPS fixes. **Success:** a hyperbola on a GPS line fits at the velocity a tape
line over the same ground would give, whether the GPS lags or not, and migration collapses it at that
velocity.

## 2. Goals, non-goals, anti-goals

Goals:
- Velocity fits, the tracer and migration on a GPS line measure along-line distance with the wheel:
  trace number ÷ traces per metre.
- Carries are breaks: a fit or a traced box does not reach across one; migration leaves the carry empty
  at its length.
- Saved fits on GPS lines are measured again with the wheel; applied velocities that no longer match their
  fits are flagged, not changed.

Non-goals:
- **Drawing by the wheel** on True distance ("option C" in #262). The profile still looks squeezed where
  the GPS lags; the measurements are right. Trim traces already draws by the wheel.
- The GPS keeps every job that is about *where*: placing the line, finding carries, drawing the profile at
  true distance, the hover read-out's "m along", the "X m selected" read-out, a pick's `distance_m`
  attribute, line lengths, destagger's Measure.
- Tape lines and grid lines: they already measure by the wheel. Nothing about them changes.
- Special handling for past velocities. The author: everything so far has been testing.

Anti-goals:
- A slice's depth changing without the author doing anything. Applied velocities are never rewritten.
- Two rulers. Trim traces' drawing and the measurements use the same one, so what the author sees with
  Trim traces on is what is measured.
- A fit across a carry that silently reads a number.

## 3. Approaches

Considered with the author, 2026-12-02:

- **A. One ruler for the whole line, the one Trim traces draws with (chosen).** Traces 1/tpm apart; each
  carry a gap at its GPS length. Fits and the tracer refuse to cross a carry. Migration keeps Plan A's
  machinery: an even grid at 1/tpm, carry gaps left empty. Trade-off: carry lengths still come from the
  GPS, but they only set how far apart two stretches sit in migration, never a fit.
- **B. A separate wheel ruler per stretch between carries.** Same fits as A. Migration runs per stretch,
  as short tape lines. No GPS in any measurement, but every stretch end is a hard migration edge even
  across a short carry, and the line has to be split and rejoined around migration.
- **Wheel straight through, carries ignored.** Ruled out: it joins both sides of a carry as if they
  touched.

## 4. Design

### 4.1 The ruler (core)

Move `wheel_with_carries` from `qgis/ui/trace_axis.py` into core (beside `gap_steps` in
`core/geometry/spacing.py`, or wherever the builder finds it fits), unchanged in behaviour: it returns the
wheel positions and the gap flags. `qgis/ui/trace_axis.py` imports it from there; Trim traces' drawing
does not change.

`Line` gets the measuring ruler (name the builder's; `measure_distance()` below):
- **A GPS line on True distance** (`TrackPlacement`, not `even`): `wheel_with_carries(distance_along(),
  traces_per_metre)`, with its gap flags (the carries).
- **A GPS line set to Even**: the plain wheel, trace number ÷ traces per metre from the line's first
  distance, running the same way, with no carries. Not `distance_along()`: `TrackPlacement` ignores
  `even` there and would hand back the squeezed GPS distance. This matches how an Even line is already
  drawn (one column per trace) and migrated (at the header's spacing, the wheel). Even is what someone
  picks for a line whose GPS is bad, so it must not keep the GPS ruler. *(My call, from the builder
  check: the first draft said `distance_along()` here, which contradicted the intent.)*
- **Every other line** (tape, grid): `distance_along()`, which is already the wheel. No carries.
- **A GPS line with no usable traces per metre** (`wheel_with_carries` gives None): `distance_along()`,
  and the velocity read-out says the line is measured by the GPS because it has no wheel calibration.
  (Builder's call on exact wording.)

It includes trimmed traces, as `distance_along()` does: a trimmed trace keeps its 1/tpm.

### 4.2 Fits, the tracer and their curves (`qgis/ui/profile_dock.py`)

`_velocity_axis` returns the measuring ruler instead of `distance_along()`. Every caller that maps traces
to metres for velocity work follows: the working dots (`velocity_points_in_metres`), the live read-out and
Apply, the radar-clock note's fit, Save fit's `apex_trace`, the drawn curves (`_curve_traces`,
`velocity_curve_points`), the tracer (`_trace_box` → `trace_hyperbola`), saved fits (§4.3), and the
velocity dialog (`qgis/ui/velocity_dialog.py` `fits_at_line_zero`). One ruler, found in one place.

**Carries are breaks:**
- Working dots on both sides of a carry: no fit. The read-out says the points cross a carry and a fit
  stays on one side of it. Apply and Save fit are disabled, as for any fit that cannot be measured.
- A traced box that spans a carry: refused, with the reason in the box note, like the tracer's other
  refusals.
- The curve is drawn per trace, so on the True distance view it looks squeezed where the GPS lags,
  matching the squeezed hyperbola under it.

**Spin filler under a fit.** The wheel turns in place during a spin, so over untrimmed filler the wheel
over-counts and a fit there reads too fast (up to about twice). Where the working dots or a traced box
touch a suggested spin stretch that is neither trimmed nor marked Not filler (Plan C's suggestions,
`qgis/suggestions.py`), the read-out warns that the points touch suggested spin filler and to trim it or
mark it Not filler first. A warning, not a refusal: suggestions are a best guess. Points on trimmed
traces are already left out of fits. *(My call, from the builder check.)*

### 4.3 Saved fits and applied velocities

- **Saved fits are measured with the ruler.** A saved fit's points are trace indices, so measuring them
  again loses nothing. Wherever a saved fit is shown or used (`fit_at_zero` and its callers), it is
  measured from its points with the line's ruler, not only when time zero changed or a point was trimmed.
  A tape-line fit comes out as it was saved. How (always refitting, or a marker on the stored fit saying
  which ruler measured it) is the builder's; if it adds a field, the project's schema rules apply (old
  sites still open). Saving the remeasured values back is the builder's call too.
- **A saved fit that crosses a carry** (made before this) is still shown, flagged as crossing a carry,
  and cannot be applied. It is not deleted.
- **Applied velocities are not changed.** Where an applied velocity's fit now gives a different value,
  the velocity dialog says so, as it does today when time zero changed. Today's note ends "(time zero
  changed)"; it becomes neutral about the cause (e.g. "now gives 0.0750"). Re-applying is the author's.

### 4.4 Migration (`core/model/gate.py`)

`line_record` gives a GPS line on True distance the ruler as `trace_x_m` instead of `distance_along()`.
Migration's resample (`core/processing/migration.py`) then works as it does now: within a stretch the
steps are all 1/tpm; each carry is a long step, zero-filled on the even grid; trimmed traces leave a
forced gap through `trace_index`. Plan A's resampling at GPS spacing goes away with it.

**The carries must travel with the ruler.** `resample_even` finds gaps again with `gap_steps` on the
distance it is given. On the wheel ruler a carry is one step of about its GPS length, while the gap rule
wants ten usual steps: below about 18 traces per metre a 0.5 m carry would not be found, and migration
would interpolate across it. So the ruler's carry flags reach the resample (with `trace_index`'s trim
gaps), and migration does not re-derive them. This touches `Radargram` (or what the gate hands
migration) and `MigrateFk.apply`; how is the builder's. *(Found by the builder check.)*

Products that run a stack (the profile, slices, cuts, the 3D view, ParaView, surfaces) all come through
the gate, so they all migrate by the wheel.

### 4.5 Words

The user guide's velocity section says GPS lines measure velocity by the wheel and that a fit does not
cross a carry. The README's M17c entry gains Plan D.

## 5. Known limits

- **Untrimmed or trimmed spin filler next to a carry counts twice for migration.** The carry's gap has the
  GPS's length, and the spin traces after it keep 1/tpm each (trimmed or not), so the two stretches sit
  about one carry too far apart on the even grid. This only affects migration energy that reaches across
  the carry, near its edges; fits never cross a carry. Accepted for now (§2: no special-casing of
  filler).
- **The wheel is wrong over a spin.** Over untrimmed spin filler the wheel over-counts (§4.2's warning).
  The T24 squeeze is GPS lag, not filler: it starts before the doubtful gap (fixes 1095 → 1180 already
  read 0.55 of the wheel), and after the gap it lasts 289 traces (about 4.8 m of wheel at 0.40–0.46),
  where a spin filling that gap's extra 0.6 m would be about 36 traces. Lag squeezes, then jumps to catch
  up; filler jumps (the carry), then squeezes for about the carry's length.
- **A carry the GPS misses is not a break.** Carries come from the GPS (`gap_steps`). #263 (reject a
  doubtful carry) is the other direction.

## 6. Tests and checks

- Core: the ruler for each kind of line (GPS True distance with carries, GPS Even, tape, no traces per
  metre); `wheel_with_carries` behaves as before after the move.
- A fit on a synthetic GPS line whose GPS distance is squeezed to 0.4 of the wheel over the hyperbola
  reads the velocity the hyperbola was made with, not 0.4 of it. The same for the tracer and for
  migration (the migrated hyperbola collapses at its true velocity).
- Fits and boxes across a carry are refused, with the reason shown; dots touching a suggested, untrimmed
  spin stretch warn.
- Migration of a GPS line at low traces per metre (below 18) still leaves a 0.5 m carry empty.
- An Even GPS line whose GPS is squeezed fits at the wheel's velocity.
- A saved GPS fit measured with the GPS distance reads the wheel's value on open; a tape fit is unchanged;
  the velocity dialog flags an applied velocity whose fit now differs, and the applied value is unchanged.
- Real data: the line from T24 (second GPS survey). The walkthrough checks its hyperbola against the
  site's others.

## 7. Left to the builder

Names (`measure_distance`, where the core function lives), whether a stored fit gains a ruler marker and
whether remeasured fits are saved back, how the carry flags reach migration, exact read-out and note
wording within §4, and test layout.
