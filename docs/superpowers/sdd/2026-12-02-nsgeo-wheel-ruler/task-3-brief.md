### Task 3: Saved fits measured with the axis

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/velocity_fit.py` (`refit`, `fit_at_zero`)
- Test: `packages/nsgeo-core/tests/test_fit.py`

**Interfaces:**
- Consumes: `MeasuringAxis` (Task 1).
- Produces:
  - `refit(fit, distance_m, zero_ns, left_out=(), carries=None)` and `fit_at_zero(fit, distance_m, zero_ns, left_out=(), carries=None)`. `carries` is the axis's flags or None. Both raise `ValueError(CROSSES_CARRY_FIT)` when the fit's remaining points span a carry.
  - `CROSSES_CARRY_FIT = "crosses a carry, so it cannot be measured"` in `velocity_fit.py`.
  - `fit_at_zero` **always** refits (the shortcut that returned the stored fit unchanged goes): a saved fit is a record of clicked traces, measured each time with the ruler it is given. Remeasured values are not saved back.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_saved_gps_fit_reads_the_wheel_velocity`: a `StoredFit` whose points were made on a squeezed GPS distance (v stored ≈ 0.4 × true); `fit_at_zero(fit, wheel_metres, fit.zero_ns)` gives `v_m_ns` within 1% of the true velocity.
  - `test_a_tape_fit_is_unchanged`: `fit_at_zero` on the distance it was made on gives `v_m_ns`, `t0_ns`, `apex_trace` equal (to 1e-9 / exactly) to the stored ones.
  - `test_a_saved_fit_across_a_carry_cannot_be_measured`: points on both sides of a carry → `pytest.raises(ValueError, match="crosses a carry")`.

- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run core + pure; expect PASS** (other `fit_at_zero` tests may rely on the identity return: keep their intent, compare values).
- [ ] **Step 5: Commit** `Saved fits: always measured from their points, refused across a carry (#262)`.

