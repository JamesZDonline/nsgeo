### Task 6: Finding the spin traces (core)

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/suggest.py`
- Test: `packages/nsgeo-core/tests/test_suggest.py`, `packages/nsgeo-core/tests/test_suggest_real_files.py`

**Interfaces:**
- Consumes: `nsgeo.io.read_dzx` marks (`DzxMark.scan`), `nsgeo.geometry.spacing.squeezed`.
- Produces:
  - `REPEAT_FACTOR = 0.35`, `REPEAT_MIN_TRACES = 10`, `REPEAT_BRIDGE = 2`, `MARK_SNAP = 3`.
  - `@dataclass(frozen=True) class Suggestion: first: int; last: int; reason: str`
  - `step_change(data: np.ndarray, skip_rows: int) -> np.ndarray`: per step i→i+1,
    `‖xᵢ₊₁ − xᵢ‖ / ‖xᵢ‖` on `data[skip_rows:]` with the mean trace removed. Its length is
    `n_traces − 1`.
  - `find_repeats(data: np.ndarray, *, skip_rows: int, marks: Sequence[int] = (), squeezed: Sequence[tuple[int, int]] = ()) -> list[Suggestion]`
  - The reasons are fixed copy:
    - `"{n} near-identical traces"`;
    - `"; operator marks at {a} and {b}"` or `"; operator mark at {a}"` when snapped;
    - `"squeezed by the GPS"` for a squeeze-only suggestion.
  - Trace ranges are the run's traces: a run of quiet steps i..j gives traces i..j+1.

- [ ] **Step 1: Write the failing tests.**
  - Synthetic, with a random field per trace plus a repeated block:
    - `test_ten_repeated_traces_are_found` and `test_nine_are_not` (`REPEAT_MIN_TRACES` boundary);
    - `test_a_bridge_of_two_loud_steps_merges` and `test_three_do_not`;
    - `test_edges_snap_to_a_mark_within_three` and `test_not_from_four_away`;
    - `test_a_squeeze_overlapping_merges_in`;
    - `test_a_squeeze_alone_is_its_own_suggestion`.
  - Real data, indices only:
    - `test_file016_spin` == `Suggestion(355, 421, ...)`, with a reason naming marks 354 and 421;
    - `test_file028_first_spin` covers 843–921;
    - `test_file011_pause` covers 31–42;
    - `test_file028_second_spin_reported`: assert only that at least one suggestion lies inside
      1264–1360, and record what it gives in the report.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - `skip_rows`: the caller passes the raw first break's row plus 10. A pure helper for that sits in
    the same module, from the existing first-break code.
  - Use the scratch measure in the spec §7.1 as the reference.
- [ ] **Step 4: Run them and see them pass.** If a constant has to change for the real tests to pass,
  change it in the module and in this plan's Global Constraints, and say so in the report.
- [ ] **Step 5: Commit.** `feat(trim): find repeating spin traces in a raw record (#241)`

