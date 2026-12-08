### Task 6: Real data and the words

**Files:**
- Test: `packages/nsgeo-core/tests/test_spacing_real_files.py` (or a new `test_measuring_axis_real_files.py`)
- Modify: `docs/guide/getting-started.md` (velocity section), `README.md` (M17c entry), the spec's status line

- [ ] **Step 1: Real-data test** `test_file034_is_measured_by_the_wheel` (skips without the second GPS survey; `tests/real_data.py` `GPS_LINES` or `GRID2_LINES`, whichever holds FILE__034): over traces 1204–1365 the measuring axis's steps are all `1/tpm` and its length is about 2.68 m where `distance_along()` covers about 1.07 m (assert ratio < 0.5 for the GPS, = 1 for the axis to 1e-9). Indices and metres only.
- [ ] **Step 2: Run** core real-data; expect PASS (or SKIP with the reason if the data is absent: report which).
- [ ] **Step 3: Words.** Guide: on a GPS line, velocity fits, the tracer and migration measure by the wheel; a fit or box does not cross a carry; the drawing stays at true distance, so a hyperbola can look squeezed where the GPS lags while its velocity is right. README: M17c gains **Plan D: the wheel as the ruler** ([#262]), built here and awaiting its walkthrough; add the `[#262]` link reference beside `[#261]`.
- [ ] **Step 4: Run** core + pure, lint.
- [ ] **Step 5: Commit** `Guide and README: GPS lines measure by the wheel (#262)`.
