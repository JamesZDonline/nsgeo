### Task 7: Session trim edits and the suggestion service

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py`
- Create: `packages/nsgeo-qgis/nsgeo_qgis/suggestions.py` (background jobs and cache)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_trim_session.py`

**Interfaces:**
- Consumes: Tasks 1, 2 and 6.
- Produces:
  - `Session.trim(key: str, trim: Trim) -> None`, `Session.keep(key: str, row: Trim) -> None`,
    `Session.undo_trim(key: str, index: int) -> None`, `Session.undo_keep(key: str, index: int) -> None`,
    `Session.move_trim(key: str, index: int, first: int, last: int) -> None`.
    - Each replaces the `Line` (`dataclasses.replace`), marks the site dirty and re-attaches the
      line's sources the way `set_travel_shift` does.
    - Each emits `trims_changed(key)` (new signal). The slice engine sees the fingerprint change from
      Task 3.
  - `SuggestionService(session)` with:
    - `request(keys: Sequence[str]) -> None`, run in the background;
    - `suggestions(key) -> list[Suggestion] | None`: None means not computed yet. It excludes ranges
      already trimmed and any `mostly_covered` by `line.kept`;
    - signal `ready(key)`.
  - The cache key is `(path, size, mtime_ns)`. The service never writes to the site.

- [ ] **Step 1: Write the failing tests.**
  - `test_trim_then_undo_restores_the_line`.
  - `test_keep_hides_a_suggestion_it_mostly_covers`.
  - `test_trim_marks_the_site_dirty_and_emits`.
  - `test_trims_survive_edit_lines`: a travel shift edit and Move to grid keep trims.
  - `test_suggestions_exclude_trimmed_ranges`.
  - `test_suggestions_are_cached_per_file`: a second request doesn't recompute (count calls through
    a patched `find_repeats`).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Reuse the plugin's existing background job runner, the one the loader
  and `stretch_jobs` use. Name the one you choose in the report.
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit.** `feat(trim): session trim edits and background suggestions (#241)`

