# Open a site whose data files have moved (#317) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A site whose referenced GPR or mag files have moved opens after the
user points at where they are now, instead of failing at the first missing
file.

**Architecture:** `load_site` checks every referenced file first and raises one
`MissingFilesError` listing them; with `relocated={stored: new}` it rewrites the
parsed document in memory (paths and every reference to the old line keys)
before loading. A QGIS-free `Relocator` in `nsgeo.relocate` infers folder moves,
searches folders and checks candidates; the plugin's `RelocateDialog` is a thin
view over it. The session marks a relocated site dirty and the GeoPackage's
picks are rekeyed.

**Tech Stack:** Python 3.9+, numpy, pytest; PyQt via `qgis.PyQt` for the plugin.

**Spec:** `docs/superpowers/specs/2026-12-11-nsgeo-moved-files-design.md`

## Global Constraints

- Opening never writes `survey.nsgeo.json` or any survey data file; a
  cancelled open leaves the site file byte-for-byte unchanged.
- Folder-move logic lives in nsgeo-core with no QGIS import.
- No real machine paths in code, tests, docs or commits: tests use `tmp_path`;
  docs use made-up paths like `/media/drive/Survey` and `~/Data/Survey`.
- `MissingFilesError` subclasses `ProjectError`; its message starts
  "referenced file does not exist".
- New public names are listed in `packages/nsgeo-core/README.md`'s Public API.
- Python 3.9 syntax (ruff target py39): `from __future__ import annotations`.

## Review Focus

- A relocated line's processing stack, velocity record members, cube and
  slice-source line lists follow its new key (Task 1 tests this).
- A stored path that was relative (inside the site folder) and is missing is
  relocatable too, not only absolute ones (Task 2 test
  `test_relative_missing_file_relocates`).
- A pick that is itself one of the missing files' old location (the old drive
  came back) is accepted as found (Task 2 `test_point_at_original_place`).
- Search a folder… on a folder with no matches leaves everything missing and
  says so (Task 2 `test_search_finds_nothing`).
- Cancel with a site already open keeps that site open and unchanged (Task 4
  `test_cancel_keeps_current_site`).

---

### Task 1: `load_site` collects every missing file and accepts relocations

**Files:**
- Modify: `packages/nsgeo-core/src/nsgeo/project.py`
- Modify: `packages/nsgeo-core/src/nsgeo/model/survey.py` (`Site.relocated_keys`)
- Test: `packages/nsgeo-core/tests/test_relocate.py` (new)

**Interfaces:**
- Produces: `MissingFile(kind: str, stored: str, expected: Path, label: str)`
  (frozen dataclass, kind "line"|"mag"); `MissingFilesError(ProjectError)` with
  `.missing: tuple[MissingFile, ...]`; `load_site(path, *, relocated:
  Mapping[str, str | Path] | None = None) -> Site`; `Site.relocated_keys:
  dict[str, str]` (old key -> new key, never saved); private
  `_read_doc(path) -> dict`, `_missing_files(doc, root) -> list[MissingFile]`.

- [ ] Write failing tests: a site saved with `allow_absolute=True` whose data
  folder (outside the site folder) is renamed raises `MissingFilesError` with
  all three lines and the mag file in `.missing`, message starting
  "referenced file does not exist"; `load_site(path, relocated={...})` opens it,
  `line.path` is the new path, `site.stacks`, a line's velocity record member
  `line_key`, `site.cubes[...]["lines"]` and `site.slice_sources[...]["lines"]`
  use the new key; `site.relocated_keys` maps old to new; the JSON bytes are
  unchanged after both calls.
- [ ] Run, see them fail.
- [ ] Implement: scan entries for missing files before reading anything;
  `_relocate_doc(doc, root, relocated) -> (doc, renamed)` deep-copies and
  rewrites line/mag `path`, then renames keys in line and grid
  `velocity_source.members[].line_key`, `cubes[*].lines`,
  `slice_sources[*].lines`. New key = `line_key(new, root, allow_absolute=True)`;
  old key = the same of the old expected path.
- [ ] Run tests (core tier for `test_project*.py` too), commit.

### Task 2: `nsgeo.relocate` — folder moves, search, same-file check

**Files:**
- Create: `packages/nsgeo-core/src/nsgeo/relocate.py`
- Modify: `packages/nsgeo-core/README.md` (Public API: `nsgeo.relocate`, new
  `nsgeo.project` names)
- Test: `packages/nsgeo-core/tests/test_relocate.py`

**Interfaces:**
- Consumes: Task 1's `MissingFile`, `MissingFilesError`, `_read_doc`,
  `_missing_files`.
- Produces: `folder_move(old: PurePath, new: Path) -> tuple[PurePath, Path] |
  None`; `relocation_problem(missing: MissingFile, entry: dict, candidate: Path)
  -> str | None`; `class Relocator(json_path)` with `.missing`, `.found:
  dict[str, Path]`, `.refused: dict[str, str]`, `.still_missing ->
  list[MissingFile]`, `.groups() -> list[tuple[PurePath, list[MissingFile]]]`,
  `.point(stored, path) -> Outcome`, `.search(folder) -> Outcome`,
  `.choose(stored, path) -> str | None`; `Outcome(found: list[str], refused:
  dict[str, str], ambiguous: dict[str, list[Path]])`.

- [ ] Write failing tests: `folder_move` (shared tail, renamed parent, names
  differ -> None); point at one -> the rest of the folder found; two old
  folders (one pick moves only its own); a name found twice in a searched folder
  -> ambiguous, `choose` resolves; same-named GPR file of another format or with
  too few traces for the saved trims -> refused with a reason; same-named mag
  file with fewer traverses than its corrections name, or not Grad601 ->
  refused; the Review Focus cases above; a full flow ending in
  `load_site(path, relocated=r.found)` then `save_site` records relative paths
  for files moved into the site folder.
- [ ] Run, see them fail.
- [ ] Implement. Search walks with `os.walk` once, exact file names, skipping
  dot-folders.
- [ ] Run the core tier, ruff, mypy; commit.

### Task 3: Session opens with relocations, marks dirty, picks follow

**Files:**
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/session.py` (`open_site(json_path,
  relocated=None)`)
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/layers.py` (rekey `picks` rows from
  `site.relocated_keys` on the open's refresh, before `follow_lines`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_relocate.py` (new)

- [ ] Failing tests: relocated open is dirty and keyed by the new paths; a
  plain open is not dirty; a pick written under the old key shows under the new
  key after the relocated open.
- [ ] Implement, run, commit.

### Task 4: The dialog and the plugin's open path

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/ui/relocate_dialog.py`
- Modify: `packages/nsgeo-qgis/nsgeo_qgis/plugin.py` (`open_site`)
- Test: `packages/nsgeo-qgis/tests/qgis/test_plugin_relocate.py`

**Interfaces:**
- Consumes: Task 2's `Relocator`, Task 3's `open_site(..., relocated=...)`.
- Produces: `RelocateDialog(relocator, parent=None)`; `.locate(stored, path)`,
  `.search_folder(folder)` (the button slots call these after their file
  dialog), `.found() -> dict[str, Path]`, `open_button`, `status`, `tree`.

- [ ] Failing tests: Open is off until every file is found; Locate fills the
  rest of the folder; Search with an ambiguous name asks (patched
  `QInputDialog.getItem`) and uses the answer; a refused file shows its reason;
  the plugin's open path with the dialog patched to accept opens dirty and the
  message bar says to save; Cancel leaves the file byte-identical and any
  current site open.
- [ ] Implement, run the relocate tests, commit.

### Task 5: Guide, roadmap, full verification

- [ ] `docs/guide/getting-started.md`: "Moving a site and its data".
- [ ] README roadmap line, if one fits.
- [ ] ruff check, ruff format --check, mypy (CI's command); core tier; pure
  tier; whole QGIS tier via `qgis_tests.sh full`. Record counts.
- [ ] Commit.
