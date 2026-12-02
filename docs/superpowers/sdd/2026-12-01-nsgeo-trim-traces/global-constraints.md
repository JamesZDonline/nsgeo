## Global Constraints

- **Before Task 1.** This builds on M17c Plan A (PR #260). After #260 merges, run
  `git merge origin/main` in this worktree. Then link every entry of the main checkout's
  `packages/nsgeo-core/tests/data/local/` into this worktree's, or every real-data test silently
  skips. Line numbers in the spec's §10 are from the Plan A branch; re-check them.
- **Privacy:** "I'm fine with it as long as there are no coordinates and the site name isn't added."
  - No real coordinate and no site name in any committed file, test, docstring, commit message or
    report.
  - Real-data tests read `tests/data/local/` (gitignored) and assert only on trace indices, counts,
    steps and metres along a line.
  - Synthetic GPS uses the existing made-up place (lat 45.2, lon 10.5, EPSG:32632).
- **Trace numbers never change.** Every user-visible trace number is the original 0-based number:
  picks, marks, read-out, strip rows and velocity fits.
- **No trimmed value reaches any product** (spec §3 anti-goals): profile image, slices cube, sections,
  ParaView volume and picks, surfaces, the 3-D view, migration, first-break time zero, destagger,
  the hyperbola tracer.
- **The gate invariant:** outside `nsgeo/model/gate.py` and the loader that feeds the profile, no
  code calls `Line.load()`, `read_samples(` or `Radargram.from_profile(` to feed a product. A test
  enforces it (Task 3).
- **Copy, verbatim:**
  - Button `Trim traces`.
  - Strip title `Traces to trim on this line`; strip count `{n} to check` or `all decided`.
  - Row states `Suggested · Spin filler`, `Trimmed · Spin filler`, `Trimmed · Yours`,
    `Not filler · Spin filler` (was `Kept · Spin filler` until the walkthrough, 2026-12-02).
  - Buttons `Trim`, `Not filler` (was `Keep`), `Undo`.
  - Strip foot: "Drag across the profile to mark traces of your own. Drag an outline's edge to move
    it; it snaps to whole traces."
  - Chip `spin? {a}–{b}`.
  - Read-out over trimmed traces `(trimmed: traces {a}–{b})`, or `(trimmed: trace {a})` for one. The
    suggestion read-out suffix is ` · suggested: spin filler`.
  - Survey badge: `{n}` for undecided, `{n} trimmed` grey when all are decided.
  - En dashes in ranges.
- **Exact values (spec §6, §7.1):**
  - `MIN_GAP_M = 0.5` (Plan A's).
  - `CARRY_RATIO = 2.0`: a carry needs GPS ≥ 2 × wheel distance as well as ≥ 0.5 m more.
  - `REPEAT_FACTOR = 0.35`, `REPEAT_MIN_TRACES = 10`, `REPEAT_BRIDGE = 2`, `MARK_SNAP = 3`. These
    are starting values: re-measure them, and report any change.
- **Schema:** trims are saved in the current unreleased schema. A site with any trims or kept rows
  saves as at least `TRACK_SCHEMA_VERSION`, so an older nsgeo refuses it rather than silently showing
  trimmed traces. If M19's schema 5 is on main first, use that instead.
- **Platforms and tools:** commands from the worktree root.
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`. Add `-m real_data` for that tier. **Never run the whole QGIS tier.**
  - Lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`. Use the
    worktree's `.venv-tools` only. If it is missing, make it as the laptop memory note says.
  - Types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
  - Core stays numpy-only.
- **Git:** add files by name, never `.venv-tools`. Never bare `git stash`. Commit messages are in the
  style of `git log`, end with `(#241)`, and carry the Co-Authored-By line.

## Review Focus

1. **Every trace trimmed, or the first or last trace trimmed.** If `kept_index()` is empty:
   - the profile shows the message `Every trace on this line is trimmed`;
   - slices skip the line, naming it;
   - nothing raises.

   Tests in Task 2 (gate), Task 3 (slices) and Task 5 (profile).
2. **A trim, then a change to the line's processing preset or its placement** (Edit lines travel
   shift, Move to grid, Spacing). Trims survive the edit, and the slices re-prepare with no trimmed
   trace. Tests in Task 1 (`dataclasses.replace` keeps trims; `TrackEdit` keeps them) and Task 3
   (fingerprint).
3. **A pick or a velocity-fit point on a trimmed trace, then Undo.**
   - While trimmed: greyed, left out of surfaces, ParaView and 3-D. A click on a trimmed column
     picks nothing.
   - After Undo: back exactly as before.

   Tests in Task 3 (`place_picks`) and Task 5.
4. **A DZT shorter than the saved trims say** (file replaced). The trims are clipped to the file
   on load, and a trim wholly beyond the end is dropped with a log line. Test in Task 1.
5. **A tape-only site with trims, saved.** It writes `TRACK_SCHEMA_VERSION`, not 1, so 0.4.0
   refuses it. Test in Task 1.

