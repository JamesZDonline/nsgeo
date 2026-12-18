# Open a site whose data files have moved (#317) — design

## Intent

A site saved with its survey files on an external or shared drive records
those files by absolute path. When the files later move (copied to a local
disk, or the drive mounts somewhere else), `load_site` refuses the whole site
at the first missing file, and the only way back in is to edit
`survey.nsgeo.json` by hand. The owner wants to open such a site by pointing
nsgeo at where the files are now.

## Goals

1. When files are missing, a dialog lists every one of them, grouped by the
   folder they were in, instead of the error.
2. Pointing at the new place of one missing file works out how its folder
   moved and applies that move to every other missing file under the old
   folder. **Search a folder…** finds the rest by name and asks when a name
   matches more than one file. Browsing for one file at a time stays possible.
3. The site opens with the new paths and is marked as having unsaved changes.
   The next save records them: relative for a file now inside the site
   folder, absolute (after the existing question) for one still outside it.
4. While any file is still missing, Open stays off and the dialog says which
   files; Cancel leaves everything as it was.

## Non-goals

- Opening a site with files still missing (#317 item 4's follow-up).
- Relinking files of a site that is already open.
- Any change to save beyond recording the new paths.

## Anti-goals

- Opening writes `survey.nsgeo.json` or any survey data file.
- A same-named file that holds different data is used silently.
- A relocated line loses its processing, velocity records, slice choices or
  picks because its key (its stored path) changed.

## How it works today

- `load_site` (`nsgeo/project.py`) checks each line entry, then each mag
  entry, and raises `ProjectError("referenced file does not exist: …")` at the
  first missing one.
- A line's stored path is also its **key**: `site.stacks` is keyed by it, and
  it is written into velocity records (`velocity_source.members[].line_key`
  on lines and grids), cube records (`cubes[*].lines`), slice sources
  (`slice_sources[*].lines`) and, in the site's GeoPackage, every `picks` row
  (`line_key`). A relocated file gets a new key (the new absolute path, or a
  relative one inside the site folder), so each of those must follow.
- The plugin has one open path: `NsgeoPlugin.open_site` →
  `SiteSession.open_site` → `load_site`. Opening already writes the
  GeoPackage (derived tables are refilled and picks follow their lines).

## Approaches considered

**Where the remap lives.**

- **A. Rewrite the parsed document before loading (chosen).** `load_site`
  takes `relocated: {stored path: new path}`. Before anything is read, the
  parsed JSON is rewritten in memory: each relocated entry's `path` becomes
  the new key, and every reference to the old key (velocity record members,
  cube and slice-source line lists) is renamed. Everything downstream loads
  exactly as for a file saved that way, so stacks, records and slice choices
  follow with no special cases. The JSON on disk is never touched.
- B. Load with the old paths and patch the `Site` afterwards. Every
  structure that holds a key would need its own rename, in two places (load
  and the session), and a missing file cannot be loaded at all to patch.
- C. Let `Line` carry both its stored and its actual path. Touches every
  consumer of `line.path`; far larger than #317.

**How the open path collects every missing file.**

- **A. `load_site` checks every referenced file first, then raises one
  `MissingFilesError(ProjectError)` carrying them all (chosen).** It is a
  `ProjectError`, so every existing caller and message keeps working, and its
  message still begins "referenced file does not exist".
- B. A separate `missing_files(path)` the plugin calls before `load_site`.
  Two functions must then agree on what "missing" means; A keeps it in one.

**The dialog's engine.** A stateful `Relocator` in nsgeo-core holds the
parsed document, the missing files, what has been found and why a candidate
was refused. The plugin's dialog is a thin view over it, so every rule is
tested on plain paths without QGIS.

## Design

### nsgeo-core: `nsgeo.relocate` (new public module)

- `MissingFile` (frozen): `kind` ("line" or "mag"), `stored` (the string in
  the JSON), `expected` (the absolute path it was looked for at), `label`
  (the line's label or file name; the mag grid id).
- `MissingFilesError(ProjectError)`: `.missing` is every missing file, in
  file order (lines, then mag files).
- `folder_move(old, new)` → `(old_folder, new_folder)` or None: the longest
  run of trailing path parts the two share (at least the file name) is taken
  as unchanged; what precedes it on each side is the old and new folder.
  None when the file names differ (then the pick moves only that file).
- `relocation_problem(...)`: why a candidate is not the same file, or None.
  - GPR line: same registered format (by extension, any case); its header
    reads (so a DT1's .HD and the like must be beside it); and its trace
    and sample counts match the ones saved with it (after the walkthrough,
    below). A site saved before the counts were needs only every trace it
    refers to (trims, kept rows, real carries, a GPS line's fixes).
  - Mag file: it reads as a Grad601 file with the traverse and reading
    counts saved with it; a site saved before the counts were has every
    traverse its corrections name (owner's answer 1).
- `Relocator(json_path)`: reads the JSON (never writes), finds every missing
  file. `found` (`{stored: Path}`), `refused` (`{stored: reason}`),
  `still_missing`, `groups()` (missing files by old folder, in first-seen
  order). Actions:
  - `point(stored, new_path)`: checks the pick, records it, infers the
    folder move and tries it on every still-missing file under the old
    folder; returns what it found and refused.
  - `search(folder)`: walks the folder once, matches still-missing files by
    exact file name; a name with one same-data match is found, one with
    several is returned for the user to choose (`choose(stored, path)`).
    Candidates that fail the check are not offered; when every candidate
    fails, the reason is recorded.
  - `choose(stored, path)`: one file, checked; no folder inference (this is
    also how an odd one out is browsed for, when its name differs).
- `load_site(path, *, relocated=None)`: rewrites the document as above and
  loads. `site.relocated_keys` (`{old key: new key}`, never saved, like
  `load_notes`) tells the front end which keys changed.

### nsgeo-qgis

- `SiteSession.open_site(json_path, relocated=None)`: loads with the
  relocation, installs, and marks the site dirty when anything was
  relocated. The existing save path then records the new paths, asking the
  absolute-path question only for files still outside the site folder.
- `NsgeoPlugin.open_site`: on `MissingFilesError`, shows
  `RelocateDialog(Relocator(path))`. Open retries with the found paths;
  Cancel returns with nothing changed (the current site stays open if one
  was).
- `RelocateDialog` (`ui/relocate_dialog.py`): a tree of the missing files
  grouped by old folder, each row with its kind and status (still missing /
  the new path / why refused); **Locate…** for the selected file,
  **Search a folder…**, a status line, **Open** (on only when nothing is
  missing) and **Cancel**. An ambiguous name asks with a list of its
  candidates. *Wording: question `dialog-wording`.*
- `SiteLayers`: picks on a relocated line follow it under its new key; the
  GeoPackage is re-filed only on save (owner's answer 5).

### Guide

`docs/guide/getting-started.md` gains "Moving a site and its data": moving
the whole site folder just works; data outside it is found with the dialog;
save afterwards; move data into the site folder to make it portable.

## Calls made by the builder

- The longest shared tail decides the folder move, so a pick in a sibling
  folder of the old survey folder still carries the rest.
- A pick whose file name differs from the missing file's moves only that one.
- Search matches exact file names; same-data checks narrow candidates before
  asking.
- Picks: superseded by the owner's answer 5 below.

## The owner's answers (2026-12-12)

"Go with your recommendations", and one change to the picks call:

1. `mag-same-file`: **A.** Save records each mag entry's `n_traverses` and
   `n_readings` (extra keys, no schema bump; older builds ignore them). A
   relocated `.dat` must match them exactly. A site saved before has no
   counts, and gets the weaker check (Grad601, every corrected traverse).
2. `two-folders`: **A.** One pick moves only its own old folder.
3. `dialog-wording`: as built.
4. `search-match`: **A.** Exact file names; only same-data candidates offered.
5. Picks: **B.** The GeoPackage's `picks` rows are not rewritten on open.
   They are re-filed under the new keys on save, when the survey file
   records the new paths. Until then `SiteLayers` maps an old key to the new
   one on every pick read, and files a new pick on a relocated line under
   the old key, so the picks show on the relocated line in that session and
   an unsaved session leaves the GeoPackage untouched.

## After the walkthrough (2026-12-14)

R4 failed: a decoy `FILE__003.DZT` (another line's data, fewer traces) was
taken for a plain tape line. A GPR line was checked only against the traces
the site names (trims, kept rows, real carries, GPS fixes, fits), and a tape
line with none of those names no trace, so any readable file of its name
passed. GSSI repeats its file names in every project folder, so this is the
common case. The owner chose to fix it before merging, as answer 1 does for
mag files: save records each line's `n_traces` and `n_samples` (extra keys,
no schema bump; older builds ignore them), and a relocated line must match
both exactly. A site saved before has no counts and keeps the weaker check.
R3 (the mag files followed the GPR line) and R7 (the GeoPackage's bytes
change on open) were the walkthrough page's wrong expectations: the inferred
move was the whole walk folder, and every open rebuilds the grids and lines
tables on main too, leaving `picks` alone.

After code review: one file is never used for two (refused in the
`Relocator`, and by `load_site` for a relocation that would make two entries
one file); same-named files (GSSI's `FILE____001.DZT`) are told apart by
their old folders when searching.

## Tests

nsgeo-core (`tests/test_relocate.py`): the error lists every missing file;
pointing at one relocates the rest of its folder; two old folders; a name
found twice in a searched folder; a same-named file that is not the same
data (GPR and mag); Cancel (no load) leaves the site file byte-for-byte
unchanged, and so does a relocated load; the next save records relative
paths for files now inside the site folder; stacks, velocity records, cube
and slice-source line lists follow the new key.

nsgeo-qgis: the dialog's states (Open off until all found, Locate, Search
with a chooser, refusal reasons, Cancel) and the plugin's open path end to
end, including the site marked dirty, picks following their lines and re-filed only on save, and Cancel leaving the
file untouched.

## Built surfaces after a move (owner's answer, 2026-12-15)

A built surface's `picks` and `source` input hashes include its lines' keys, so
after a relocated open every built surface on a moved grid read stale only
because the paths changed. The owner chose option A: on the save that files
the picks under the new keys, `Surfaces` checks each built surface. If its
stored inputs equal `inputs(..., as_keys=new->old)` (it was current before the
move), its `picks` and `source` hashes and its outliers' `line_key`s are
rewritten under the new keys, with a build's `.part` + `os.replace` write. A
surface stale before the move is left as it is, and nothing is written on
open, on Cancel, or for a session closed without a save. The grid's 3-D fill
cache is not renamed (the optional extra, not chosen): its name hashes the
line keys, so the first 3-D export or rebuild after a move refills the grid.
The Surfaces dock and the map's surface layers refresh on `saved`.

