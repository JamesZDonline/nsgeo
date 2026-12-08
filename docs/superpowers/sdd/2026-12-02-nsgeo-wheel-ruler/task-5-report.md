# Task 5 report: the velocity dialog

Status: DONE_WITH_CONCERNS (concerns are small; see the end).

Commits (not pushed):
- `40418319` Tests: dialog fixtures from real hyperbola points (#262)
- `b240a023` Velocity dialog: fits by the wheel; changed applied velocities flagged (#262)

## Step 0 (ruling R3): fixtures from real hyperbola points

Before any change the two dialog files had **39** failures, not 36: 26 in
`test_plugin_velocity_dialog.py` and 13 in `test_plugin_grid_velocity_dialog.py`. The 3 extra were in the
line file, and they also came from the fake-points fixture: two profile-label tests that check "fit at
18.4 ns" / "fit at 9.8 ns", and one about a delete.

- New in `packages/nsgeo-qgis/tests/plugin_testing.py`:
  - `synthetic_metres(n_traces=60)` gives the measuring axis of a `synthetic_dzt` grid line. It comes from a
    real `Line.measuring_axis()`, so it matches the plugin fixtures' lines bit for bit. It is cached.
  - `hyperbola_stored_fit(metres, t0, v, sigma, *, apex, n, spread=6, fitted_at)` places `n` clicks on a
    hyperbola with the apex at trace `apex`, clicked first, then ±6, ±12… traces in turn. A fixed
    "wiggle" is added to them, with the parts the fit can absorb (t0, curvature, apex) projected out.
    Newton's method then solves for the hyperbola's t0 and v and the wiggle's size, so that
    `fit_at_zero` on the points gives the requested t0, v and σ to within about 1e-15. The function
    returns that measured `StoredFit`, so the dialog's refit reproduces it exactly. Results are cached,
    and solving takes about 0.15 s.
- In both files, `_stored(...)` now calls it. The line file's `rms=` parameter is gone, because real
  points set the rms.
- Assertions that changed while keeping their intent:
  - Exact `VelocityModel.constant(0.12)` and similar literals now read the saved fit's measured `v_m_ns`,
    plus a `pytest.approx(literal, abs=1e-12)`. Affected: selecting-and-accepting, exact-velocity-not-rounding,
    deleting-another-fit, apply-after-delete, deleting-the-fit-behind-the-velocity, use-average-one-tick,
    picked-row (line and grid).
  - `_expected_mean` (line) and the new `_saved_mean` (grid) average the saved fits' measured numbers,
    not the literals.
  - The line file's first test asserts the fits' own rms (`f"{fit.rms_ns:.2f}"`), not 0.31 and 0.52.
- **A test whose intent depended on stored numbers differing from their points:**
  `test_a_zero_sigma_fit_ticked_shows_why_and_disables_use_average`. Real points cannot measure σ = 0:
  points exactly on the curve give about 1e-15, which can still be weighted. The test now monkeypatches
  `velocity_dialog.fit_at_zero` so the 20 ns fit measures σ 0. Its intent is kept: a measured σ of 0
  shows why and disables Use average.
- Result on the unchanged dialog code: both files **113 passed**. Committed separately as `40418319`.

## Implemented

`packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
- `fits_at_line_zero` measures with `line.measuring_axis()` (`axis.metres`) and passes
  `carries=axis.carries`. Its reasons dict keeps the `ValueError` text, so a carry shows as
  `CROSSES_CARRY_FIT`. The unknown-zero and no-calibration paths are unchanged and still return the
  stored fits.
- New `_crosses_carry(ref)` checks `_unusable[ref] == CROSSES_CARRY_FIT`. A fit across a carry:
  - Its flag cell reads `crosses a carry, so it cannot be measured`, not
    "cannot be fitted at this time zero: …".
  - Its `v ± σ` and `rms` cells read `—`, so no stored velocity is shown. Its t0 and point count are
    still shown so the fit can be identified.
  - It is left out of the disagreement flags, because it has no usable velocity.
  - The member note reads `{who}: crosses a carry, so it cannot be measured`.
  - The delete prompt reads `Delete {who} (crosses a carry, so it cannot be measured)?` instead of its
    stored v.
  - It cannot be ticked, picked or applied. The existing unusable-fit machinery (`_pick`,
    `selected_fit_id`, `_initial_ticks`, `_set_checks`, `_outcome`) already enforces this. It can still
    be selected and deleted.
  - Other refit failures behave as before: the stored numbers are shown with
    "cannot be fitted at this time zero: …".
- The changed-fit note is now `{who} now gives {v:.4f}`, without the " (time zero changed)" suffix.
- Applied velocities are never rewritten. An untouched Apply keeps both the velocity and the record.

`packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (decision 3, only these two places)
- `_fit_t0_at_line_zero` returns `float | None`: None when the fit crosses a carry, and the stored t0
  as before for other failures or an unknown zero.
- `velocity_source` shows `line override (its fit crosses a carry, so it cannot be measured)` for such
  an applied fit. Otherwise it is unchanged.

## Tests (new)

Shared helpers in `plugin_testing.py`:
- `WALK_N`, `WALK_TPM`, `WALK_APEX`, `SQUEEZED_WALK`, `CARRIED_WALK`, `WALK_CLICKS`: 120 traces at 60 per
  metre, a squeeze over traces 20–100, and a 1.5 m carry between traces 59 and 60.
- `fit_saved_on(ruler)`: a fit saved before #262. Its clicks are on the wheel's hyperbola (20 ns,
  0.1 m/ns), and its numbers were measured with `ruler` (the GPS, or the plain wheel for an Even line).

`test_plugin_velocity_dialog.py` (fixture `gps_site`: a bare `SiteSession` in the GPS CRS):
- `test_a_gps_fit_is_listed_at_its_wheel_velocity[False|True]` (True distance and Even): stored about
  0.04 by the GPS, listed and picked at 0.1 ± 5e-4, with no flag.
- `test_an_applied_velocity_whose_fit_changed_is_flagged_not_changed`: the note contains
  `FILE__001's fit at 20.0 ns now gives {new:.4f}` and no "time zero changed". After an untouched Apply,
  the velocity is still the old GPS value and the record is unchanged.
- `test_a_fit_across_a_carry_is_listed_and_cannot_be_applied`: the flag has the carry text and no
  "time zero", the stored v is not in the row, the fit is not checkable, nothing is ticked, Use average
  is disabled, the box is not filled on select, `selected_fit_id` is None, Apply sets nothing, and the
  fit is kept.
- `test_an_applied_fit_now_across_a_carry_is_named_in_the_note`: the note reads
  `FILE__001's fit at 20.0 ns: crosses a carry, so it cannot be measured`, and an untouched dialog
  keeps the velocity and record.
- `test_the_profile_label_names_an_applied_fit_that_now_crosses_a_carry` (decision 3).

`test_plugin_grid_velocity_dialog.py` (fixture `gps_grid`: a squeezed and a carried line on grid G):
- `test_a_gps_fit_is_listed_at_its_wheel_velocity`
- `test_an_applied_velocity_whose_fit_changed_is_flagged_not_changed`: same checks against the grid's
  velocity and record.
- `test_a_fit_across_a_carry_is_listed_and_cannot_be_applied`: next to the other line's usable fit; the
  flag, the `—` cell, the tick, the note naming the carry, a pick that keeps the box, and the chosen
  source being only the squeezed fit.

### RED (before the implementation, with the rebuilt fixtures committed)

```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh \
  packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py packages/nsgeo-qgis/tests/qgis/test_plugin_grid_velocity_dialog.py \
  -q -p no:cacheprovider -k "gps_fit or applied_velocity_whose or across_a_carry or now_across"
E       assert 0.04 == 0.1 ± 5.0e-04                       (x3: listed at the GPS velocity)
E       assert "FILE__001's fit at 20.0 ns now gives 0.0400" in "This velocity is FILE__001's fit at 20.0 ns (applied 2026-11-21)."   (x2)
E       AssertionError: assert 'crosses a carry, so it cannot be measured' in 'cannot be fitted at this time zero: The fitted velocity, 0.544 m/ns, exceeds the speed of light ...'   (x2)
E       - FILE__001's fit at 20.0 ns: crosses a carry, so it cannot be measured
E       + FILE__001's fit at 20.0 ns: cannot be measured at the current time zero
8 failed, 114 deselected
... -k "label_names_an_applied_fit"
E         - line override (its fit crosses a carry, so it cannot be measured)
E         + line override (fit at 20.0 ns)
1 failed, 89 deselected
```

### GREEN

- The 9 new tests: 8 passed at the first green run. The grid carry test had a wrong expectation of mine:
  with a record whose only member cannot be ticked, nothing starts ticked. After fixing that, it passed.
- Covering files: `test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py`,
  `test_plugin_velocity_fit.py`, `test_plugin_velocity_box.py`, `test_plugin_profile_dock.py`, and
  `test_plugin_profile_trims.py` (which calls `fits_at_line_zero`): **438 passed** in 430 s.
- Core and pure: **2407 passed, 11 skipped, 3 xfailed**.
- mypy: no issues (60 files). ruff check and ruff format --check: clean.
- Real-data tier: not run. The one real-data test in these files (Grid 2 lines) is unchanged; it lists
  wheel-measured numbers and still uses `distance_along()`, which equals the axis on a grid line.

## Files changed

- `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py`
- `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (`_fit_t0_at_line_zero` and its label line only)
- `packages/nsgeo-qgis/tests/plugin_testing.py`
- `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py`
- `packages/nsgeo-qgis/tests/qgis/test_plugin_grid_velocity_dialog.py`

## Self-review

- The copy is verbatim: the `CROSSES_CARRY_FIT` constant is used everywhere, and the changed-fit note is
  `{who} now gives {v:.4f}`.
- Nothing on the GPS-stays list was touched. The dialog only measures fits.
- No coordinates or site names were added. The GPS walks use the existing made-up place via
  `walked_gps_line`.
- `_crosses_carry` reads `_unusable`, which is filled before `_load_rows` and stays in step on delete.
- Sorting by the v or rms column still uses a carry fit's stored numbers to place its row. They are
  never shown, but the row's position reflects them. This seemed harmless.

## Concerns

1. **The flag cell's `applied_fit_note` still names a cause.** For the applied fit, the dialog's flag
   cell uses core's `applied_fit_note`, which reads
   "applied 0.0400; measured from the current time zero 0.1000". On a GPS line where only the ruler
   changed, "from the current time zero" is misleading in the same way the old "(time zero changed)"
   was. It is core copy with a core test (`test_applied_fit_note_is_quiet_when_the_velocities_agree_at_4dp`),
   outside this brief's files, so I left it alone. A neutral wording such as
   "applied 0.0400; measures 0.1000 now" is a one-line core change if wanted.
2. **Unknown zero.** When the line's time zero cannot be found (`line_zero(load=True)` is None, because
   the file is unreadable), `fits_at_line_zero` still returns the stored fits unflagged, as before and
   as the dock does ("an unknown zero shows the fit as stored"). In that state, a fit across a carry is
   listed with its stored numbers and can be applied. Closing this needs a carry check without a zero;
   I did not add one because the controller said other paths keep today's behaviour.
3. The failure count before the fixture rebuild was 39, not 36 (see Step 0).

---

# Fix round 1

## Changes

1. **Applied-fit flag text is now neutral (Important 1).** Core `applied_fit_note` now reads
   `applied {a:.4f}; now measures {c:.4f}` (`packages/nsgeo-core/src/nsgeo/velocity_fit.py`). I updated
   the core test that checked the literal. The only plugin assertion on the note,
   `test_the_dialog_flags_an_applied_velocity_its_fit_no_longer_measures`, calls `applied_fit_note(...)`
   itself, so it needed no change. The GPS "applied velocity changed" tests in both dialog files now
   also check the row's flag: it contains `applied 0.0400; now measures 0.1000` and does not mention
   "time zero".
2. **An unknown time zero no longer hides a carry (revised R1).**
   - New core `fit_crosses_carry(fit, carries, left_out=())`, exported. It is the same rule `refit`
     refuses by: points on left-out traces are dropped, and points past the end count as the end
     trace. `refit` now calls it, so there is one rule in one place and refit's behaviour is unchanged.
     I added it to core rather than repeat the rule in the dialog and the dock.
   - `fits_at_line_zero` now builds the axis before checking the zero. With an unknown zero it still
     returns the stored fits, but any fit that crosses a carry gets the reason `CROSSES_CARRY_FIT`. Such
     a fit is handled like the carry case in the main task: it is flagged, its v and rms cells show
     `—`, it is never ticked, picked or applied, and it is left out of the disagreement flags. Other
     fits keep today's unknown-zero behaviour: their stored numbers are shown and they are usable.
   - In the dock, `_fit_t0_at_line_zero` returns None (and the label reads
     `line override (its fit crosses a carry, so it cannot be measured)`) when the zero is unknown and
     the fit crosses a carry. Otherwise it returns the stored t0 as before.

## Tests written first

- Core: `test_applied_fit_note_is_quiet_when_the_velocities_agree_at_4dp` (new literal) and the new
  `test_whether_a_fit_crosses_a_carry_needs_no_zero_and_follows_refit`.
- Line dialog:
  - `test_a_fit_across_a_carry_is_flagged_even_when_the_zero_is_unknown`. The setup adds a Time zero
    step and renames the line's file, so `line_zero(load=True)` is None. A carry-crossing fit is
    flagged, shows `—`, cannot be ticked or picked, and Apply sets nothing. A fit on one side is listed
    with its stored v and is ticked.
  - `test_the_profile_label_names_the_carry_when_the_zero_is_unknown`. The setup adds a Time zero step
    with nothing attached, so `line_zero(key)` is None.
- Both dialogs: the flag-text asserts added to `test_an_applied_velocity_whose_fit_changed_is_flagged_not_changed`.

### RED

```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests -q -p no:cacheprovider -p no:xonsh -k "applied_fit_note or crosses_a_carry_needs"
E       ImportError: cannot import name 'fit_crosses_carry' from 'nsgeo.velocity_fit'
E       - applied 0.0703; now measures 0.0712
E       + applied 0.0703; measured from the current time zero 0.0712
2 failed, 1881 deselected

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh \
  .../test_plugin_velocity_dialog.py .../test_plugin_grid_velocity_dialog.py -q -p no:cacheprovider -k "applied_velocity_whose or zero_is_unknown"
E       AssertionError: assert 'applied 0.0400; now measures 0.1000' in 'applied 0.0400; measured from the current time zero 0.1000'   (line and grid)
E       AssertionError: assert 'crosses a carry, so it cannot be measured' in 'disagrees with another fit'
E         - line override (its fit crosses a carry, so it cannot be measured)
E         + line override (fit at 20.0 ns)
4 failed, 120 deselected
```

(Run alone, `packages/nsgeo-core/tests/test_velocity_fit.py` fails to collect because of an existing
circular import when `nsgeo.velocity_fit` is imported first. That is why the core run collects the
whole core suite and filters with `-k`.)

### GREEN

```
(same commands)
2 passed, 1881 deselected
4 passed, 120 deselected
```

## Verification

- QGIS: `test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py`, `test_plugin_velocity_fit.py`,
  `test_plugin_profile_dock.py` and `test_plugin_profile_trims.py`: **419 passed** in 406 s.
- Core and pure, first run: 1 failed, 2407 passed, 11 skipped, 3 xfailed. The failure was
  `test_public_api.py::test_the_readme_names_every_public_name_in_its_own_module_table`, because the new
  public name had to be listed in `packages/nsgeo-core/README.md`'s `nsgeo.velocity_fit` table. I added a
  row for it. The public-API tests now pass (`-k public`: 19 passed). Only the README changed after the
  full run.
- mypy: no issues in 60 files. ruff check and format --check: clean.

## Files changed in this round

- `packages/nsgeo-core/src/nsgeo/velocity_fit.py` (`fit_crosses_carry`, `refit` uses it, `applied_fit_note` text)
- `packages/nsgeo-core/README.md` (the new public name)
- `packages/nsgeo-core/tests/test_velocity_fit.py`
- `packages/nsgeo-qgis/nsgeo_qgis/ui/velocity_dialog.py` (`fits_at_line_zero`)
- `packages/nsgeo-qgis/nsgeo_qgis/ui/profile_dock.py` (`_fit_t0_at_line_zero` only)
- `packages/nsgeo-qgis/tests/qgis/test_plugin_velocity_dialog.py`, `test_plugin_grid_velocity_dialog.py`

## Note

The dock's `_saved_fit_state` (the read-out after Save fit) still follows its own unknown-zero rule and
shows the stored fit. It is outside both rulings, so I did not change it. It only applies to a fit
saved in this session on a line whose zero then became unknown.
