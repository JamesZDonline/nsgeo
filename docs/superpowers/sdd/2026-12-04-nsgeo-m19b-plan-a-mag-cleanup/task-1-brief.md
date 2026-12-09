### Task 1: The three mag steps in core

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/mag/steps.py`
- Modify: `packages/nsgeo-core/src/nsgeo/mag/__init__.py` (import `steps` so they register; export the names below)
- Modify: `packages/nsgeo-core/src/nsgeo/processing/base.py` (`STEP_GROUPS` gains `"Magnetometer"`; `step_instrument(name: str) -> str`; `grouped_steps(instrument: str = "gpr")`)
- Modify: `packages/nsgeo-core/src/nsgeo/processing/stack.py` only if a mag stack trips over a time-axis read (see Step 3)
- Test: `packages/nsgeo-core/tests/test_mag_steps.py` (synthetic), `packages/nsgeo-core/tests/test_mag_real_files.py` (real)
- Modify: any core test that sweeps every registered step and applies it to a `Radargram` (`test_processing_base.py`, `test_schema.py`, `test_step_titles.py`, `test_gate.py`). It sweeps GPR steps only, and the mag steps get their own sweep in `test_mag_steps.py`.

**Interfaces:**
- Produces:
  - `MagReadings` (frozen dataclass), with `replace(**changes) -> MagReadings`:
    - `data: np.ndarray`, float, `(n_rows, n_readings)` in stored row order, NaN for missing;
    - `setup: MagSetup`;
    - `notes: tuple[str, ...] = ()`.
  - The step classes, each with `instrument = "mag"`, `group = "Magnetometer"`, and `apply(rec: MagReadings) -> MagReadings` returning `rec.replace(data=new, notes=rec.notes + (note,))`:
    - `ZeroGrid`: name `"mag_zero"`, title `"Zero the grid"`, no parameters.
    - `Destripe`: name `"mag_destripe"`, title `"Destripe"`. One parameter `by`, kind `choice`, choices `("groups", "traverses")`, default `"groups"`, label `"Balance"`.
    - `Despike`: name `"mag_despike"`, title `"Despike"`. Parameters `window_m` (float, unit `"m"`, min 0.25) and `threshold` (float, label `"Threshold (MADs)"`, min 1.0). Both defaults are set in Step 5.
  - `sensor_direction_groups(setup: MagSetup, n_rows: int) -> np.ndarray`: an int group id per row. Rows share an id when they share a sensor, `(row % (setup.sensors * k)) // k` with `k = setup.passes_apart()`, and a walked direction, `walked_direction(setup, row)` from `nsgeo.mag.traverses`.
  - `MAG_STEPS: tuple[str, ...] = ("mag_zero", "mag_destripe", "mag_despike")`, the order a new grid starts in (Q1).
  - `default_mag_stack() -> list[dict]`: `[{"step": "mag_zero", "params": {}, "enabled": True}, {"step": "mag_destripe", "params": {"by": "groups"}, "enabled": False}, {"step": "mag_despike", "params": {<defaults>}, "enabled": False}]`.
  - `step_instrument(name: str) -> str`: `getattr(get_step(name), "instrument", "gpr")`.
  - `grouped_steps(instrument="gpr")`: today's output by default, and the mag group alone for `"mag"`.

- [ ] **Step 1: Write the failing synthetic tests** in `test_mag_steps.py`:
  - `test_zero_the_grid_moves_the_median_to_zero_and_keeps_nan`: data `5.0 + ramp` with two NaN. After the step, `np.nanmedian == 0` within 1e-12, the NaN mask is identical, and the note is `f"moved {-median:+.2f} nT"`.
  - `test_groups_follow_sensor_and_direction`: for `MagSetup()` (2 sensors, zigzag) and 8 rows, `sensor_direction_groups` puts rows into exactly 4 classes equal to `row % 4`. For `MagSetup(sensors=1, zigzag=False)`, one class. For `MagSetup(sensors=1)` (zigzag), `row % 2`.
  - `test_destripe_groups_sets_each_group_median_to_zero`: four groups at exactly 3.68, 4.08, 4.24 and 2.90 nT, with no noise, so the note is exact. Afterwards each group's nanmedian is 0 within 1e-9. The note is `"4 groups moved -4.24 to -2.90 nT"`, formatted as `f"{n} groups moved {lo:+.2f} to {hi:+.2f} nT"`.
  - `test_destripe_traverses_zeros_each_row`: `by="traverses"` gives each row a nanmedian of 0, and the note reads `"8 traverses moved …"`.
  - `test_a_group_with_no_readings_is_left_alone`: one group all NaN. That group stays NaN, there are no warnings (`pytest.warns` not raised, using `warnings.simplefilter("error")`), and the note ends `"; 1 left alone (no readings)"`.
  - `test_despike_replaces_a_lone_glitch_and_spares_a_wide_peak`:
    - a smooth row with one +30 nT reading, and another row with an 8-reading −100 nT peak shaped like spec §3 (−20.5, −72.5, −100, −92.2, −45.9 …);
    - at the default window and threshold, the glitch becomes its window median, and every peak reading is unchanged;
    - the note is `"1 reading replaced"` (singular) or `f"{n} readings replaced"`.
  - `test_despike_never_touches_nan`: NaN in and around a glitch stay NaN, and a NaN never counts toward the window statistics.
  - `test_mag_steps_are_mag_only_in_menus`:
    - `"mag_zero"` is not in any group of `grouped_steps()`;
    - `grouped_steps("mag") == [("Magnetometer", ["mag_zero", "mag_destripe", "mag_despike"])]`;
    - `step_instrument("dewow") == "gpr"`.
  - `test_a_mag_stack_runs_through_stepstack`:
    - `StepStack.from_dicts(default_mag_stack())`, with source `MagReadings(data, MagSetup())`;
    - `result()`, `intermediate(1)`, `result_bypassing(0)` and `difference(0)` all run;
    - `difference(0).data` equals `data - result().data` while only Zero is on.

- [ ] **Step 2: Run them.** `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests/test_mag_steps.py -q -p no:cacheprovider`. Expected: FAIL on import.

- [ ] **Step 3: Implement** `steps.py` and the `base.py` changes:
  - Despike: the window in readings is `max(3, round(window_m * setup.readings_per_metre) | 1)`, centred. The scale is `max(1.4826 * window MAD, MIN_SCALE_NT)`, with `MIN_SCALE_NT = 0.05` (the files' 2-decimal step). The test is `|x − window median| > threshold * scale`, and NaN-aware throughout.
  - If `StepStack.zero_ns`, `difference` or another path reads a Radargram-only attribute on the mag stack, guard it with `getattr` there. Don't give `MagReadings` a fake time axis.
  - Update the GPR sweeps named under Files to iterate `[n for n in available_steps() if step_instrument(n) == "gpr"]`.

- [ ] **Step 4: Run** the new file and the whole core + pure tier. Expected: PASS, with the skip count unchanged.

- [ ] **Step 5: Set Despike's starting values from the real files.** Add these real-data tests to `test_mag_real_files.py`:
  - `test_real_zero_the_grid_centres_every_grid`: nanmedian 0 for all six, NaN counts equal to `MISSING`.
  - `test_real_destripe_groups_are_row_mod_4`: for `MagSetup()` the groups equal `row % 4`. After Destripe, the four group medians are 0 within 1e-9 and the spread of example1's row-mod-4 means drops below 0.3 nT (raw 1.34 nT).
  - `test_real_despike_defaults_spare_every_clipped_peak`. At the default window and threshold:
    - example3 row 14, example6 row 32 and example2 row 24 are unchanged within ±5 readings of each row's pinned reading (its `argmin` or `argmax` of |value|);
    - example5 rows 48–51, columns 220–232, are unchanged;
    - the total replaced over all six files is between 1 and 10 (spec §3: about 5 genuine glitches).
  - `test_real_wide_despike_removes_example5s_dipole`: at a wide window (the smallest of 2, 3 or 4 m that works, keeping the default threshold), no reading with |v| ≥ 99 is left in example5 rows 48–51, columns 220–232.

  Sweep `window_m` ∈ {0.375, 0.625, 0.875} and `threshold` ∈ {3, 4, 6, 8}. Choose the smallest window, then the smallest threshold, that passes the first two tests. Put the chosen values in `Despike.schema()` defaults and the module docstring with the counts seen per file, and report them in the task report.

- [ ] **Step 6: Run the real-data tests** and confirm they ran: `-rs` shows no skip for `test_mag_real_files.py`. Expected: PASS.

- [ ] **Step 7: Commit and push.** Message: `feat(mag): Zero the grid, Destripe and Despike as mag steps (M19b)`.

---

