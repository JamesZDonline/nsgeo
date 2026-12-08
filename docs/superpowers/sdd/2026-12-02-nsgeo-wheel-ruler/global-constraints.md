## Global Constraints

- **Before Task 1 (controller).** Link every entry of the main checkout's
  `packages/nsgeo-core/tests/data/local/` into this worktree's (only `README.md` is there now), or every
  real-data test silently skips. Make `.venv-tools` (ruff, mypy) as the laptop memory note says. Never
  commit either.
- **Privacy:** "I'm fine with it as long as there are no coordinates and the site name isn't added."
  No real coordinate and no site name in any committed file, test, docstring, commit message or report.
  Real-data tests read `tests/data/local/` (gitignored) and assert only on trace indices, counts, steps
  and metres along a line. Synthetic GPS uses the existing made-up place (lat 45.2, lon 10.5,
  EPSG:32632; `tests/dzg_data.py`).
- **Trace numbers never change.** Fits store and show original 0-based trace numbers.
- **What stays on the GPS** (spec §2): placing the line, finding carries (`gap_steps`), drawing at true
  distance, the hover read-out's "m along", "X m selected", a pick's `distance_m`, line lengths,
  destagger's Measure. Do not route any of these through the measuring axis.
- **Applied velocities are never rewritten** (`VelocitySource`, `SourceFit`): only flagged.
- **Copy, verbatim:**
  - Dots across a carry (read-out): `These points cross a carry, where the cart was lifted; a fit stays on one side of it.`
  - Traced box across a carry (box note): `This box crosses a carry, where the cart was lifted; draw it on one side.`
  - Saved fit across a carry (dialog and dock): `crosses a carry, so it cannot be measured`
  - GPS line with no traces per metre (velocity note): `Measured by the GPS: this line has no traces per metre.`
  - The velocity dialog's changed-fit note: `{who} now gives {v:.4f}` (the old ` (time zero changed)` suffix goes).
- **Platforms and tools:** commands from the worktree root.
  - Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`
  - QGIS files: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider`. Add `-m real_data` for that tier. **Never run the whole QGIS tier.**
  - Lint: `.venv-tools/bin/ruff check . && .venv-tools/bin/ruff format --check .`
  - Types: `.venv-tools/bin/mypy --config-file packages/nsgeo-core/pyproject.toml --follow-imports=silent packages/nsgeo-core/src/nsgeo`
  - Core stays numpy-only. CI runs the QGIS tier under `QT_QPA_PLATFORM=offscreen` with smaller fonts
    than the laptop: never assert on pixel sizes that depend on font metrics.
- **Git:** add files by name, never `.venv-tools`. Never bare `git stash`. Commit messages in the style
  of `git log`, ending with `(#262)`, with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  commit with `git -c user.name=JamesZDonline -c user.email=jameszim.dau@gmail.com`. Do not push.

## Review Focus

1. **A GPS line set to Even whose GPS is squeezed.** Its fit reads the wheel's velocity, not the GPS's
   (spec §4.1). Test in Task 1 (axis) and Task 4 (dock read-out).
2. **Low traces per metre** (below 18) with a 0.5 m carry: migration still leaves the carry empty, not
   interpolated (spec §4.4). Test in Task 2.
3. **Trimmed traces next to a carry.** The record is compacted; the carry flag must survive compaction
   onto the step between the kept neighbours, alongside `trace_index`'s trim gap. Test in Task 2.
4. **A saved fit made before this, across a carry.** It is shown, flagged, and cannot be applied; it is
   not deleted (spec §4.3). Tests in Task 3 (core), Task 4 (dock) and Task 5 (dialog).
5. **A reversed GPS line** (distance falling). The axis runs the same way as `distance_along()`, so
   fits on reversed lines read the same velocity as forwards. Test in Task 1.

