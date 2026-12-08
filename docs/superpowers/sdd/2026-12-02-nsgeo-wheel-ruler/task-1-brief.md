### Task 1: The measuring axis in core

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/geometry/spacing.py` (gains `wheel_with_carries`, `MeasuringAxis`)
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Line.measuring_axis`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/ui/trace_axis.py` (import `wheel_with_carries` from core; delete its copy)
- Test: `packages/nsgeo-core/tests/test_measuring_axis.py` (new); `packages/nsgeo-qgis/tests/pure/test_pure_trace_axis.py` (keeps passing, imports adjusted if needed)

**Interfaces:**
- Produces:
  - `nsgeo.geometry.spacing.wheel_with_carries(distance, traces_per_metre) -> tuple[np.ndarray, np.ndarray] | None`, moved unchanged from `trace_axis.py`.
  - `@dataclass(frozen=True) class MeasuringAxis` in `spacing.py`: `metres: np.ndarray` (n,), `carries: np.ndarray` (n−1,) bool, True where the step from trace i to i+1 is a carry; `by_gps: bool`, True only for a GPS line measured by its GPS for want of traces per metre. Method `crosses_carry(self, first: int, last: int) -> bool`: any carry between traces `min(first,last)` and `max(first,last)` (indices clamped to the line).
  - `Line.measuring_axis() -> MeasuringAxis`. Raises `ValueError` exactly where `distance_along()` does.

- [ ] **Step 1: Write the failing tests** in `test_measuring_axis.py`, using the synthetic GPS helpers (`tests/dzg_data.py`, `tests/synthetic.py`) and the existing Plan A / Plan C carry fixtures as models:
  - `test_a_gps_line_on_true_distance_is_measured_by_the_wheel_with_carries`: a GPS line at 60 traces/m whose GPS covers 0.4 of the wheel over traces 100–260 and has one carry; `axis.metres` steps are `1/60` (to 1e-9) everywhere but the carry step, which equals the carry's `distance_along()` step; `axis.carries` is True only there; `by_gps is False`.
  - `test_an_even_gps_line_is_measured_by_the_plain_wheel`: the same line with `even=True`; every step is `1/60`, `carries` all False, `metres[0] == distance_along()[0]`.
  - `test_a_reversed_gps_line_runs_the_same_way`: distance falling; `metres` falls; step sizes as forwards.
  - `test_a_gps_line_with_no_traces_per_metre_is_measured_by_its_gps`: `metres` equals `distance_along()`, `by_gps is True`, `carries` from `gap_steps`.
  - `test_a_tape_line_is_measured_as_before`: `metres` equals `distance_along()`, no carries, `by_gps is False`.
  - `test_crosses_carry`: carry after trace 300 → `crosses_carry(290, 310)` True, `crosses_carry(310, 290)` True, `crosses_carry(301, 320)` False, `crosses_carry(280, 300)` False.

- [ ] **Step 2: Run them; expect FAIL** (no `measuring_axis`).

- [ ] **Step 3: Implement.** Move `wheel_with_carries` into `spacing.py`; `trace_axis.py` imports it (Trim traces' drawing unchanged). Add `MeasuringAxis`. `Line.measuring_axis()` branches on `isinstance(placement, TrackPlacement)` and `placement.even`. The Even wheel starts at `distance_along()[0]` and runs its way (same sign rule as `wheel_with_carries`). A `None` from `wheel_with_carries` falls back to `distance_along()` with `gap_steps` carries and `by_gps=True`.

- [ ] **Step 4: Run core + pure; expect PASS.** Lint and mypy clean.

- [ ] **Step 5: Commit** `Core: the measuring axis, the wheel for GPS lines with carries as breaks (#262)`.

