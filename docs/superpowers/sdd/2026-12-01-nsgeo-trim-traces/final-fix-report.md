# Trim traces: final whole-branch review, fix report (#241)

Branch `nsgeo-m17c-trim-traces`, on top of `6d8515d0`. One fix agent, test first throughout. The
reviewer's scratch tests (`test_scratch_trim.py`, `test_scratch_addstep.py`,
`test_scratch_alltrim.py`) are now real tests in the repo, as listed under each finding.

Commands, from the worktree root:

- QGIS: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src packages/nsgeo-qgis/scripts/qgis_tests.sh <files> -q -p no:cacheprovider [-m real_data]`
- Core + pure: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/packages/nsgeo-core/src ../../.venv/bin/python -m pytest packages/nsgeo-core/tests packages/nsgeo-qgis/tests/pure -q -p no:cacheprovider -p no:xonsh`

## C1 (Critical): a trim, an Undo or an edge move never re-prepared the slices

Commit `6ebc7983`.

**Change**
- `SliceEngine.__init__` connects `session.trims_changed` to a new `_on_trims_changed(key)`. The
  slot returns at once unless the engine has a source that holds `key`. Otherwise it calls
  `_on_lines_changed`, the path a moved line takes. That compares fingerprints, which already
  include `tuple(line.trims)`, so a kept-row edit (the trims unchanged) re-prepares nothing.
  - With `on_grid_moved` set (site scope, or This grid while the site shows) it goes through
    `_hand_over_the_move`: the engine clears and the owner queues the grid.
  - Otherwise the engine re-prepares itself, narrowed to the lines still on its grid.
  - `dispose()` and `detach()` disconnect it.
  - Every engine is covered because the hook is in the constructor: per grid, site scope
    (`SiteEngine`'s engines) and ParaView's temporary engine.
- `SurfaceLayers` connects `trims_changed` to `request_sync`, and `dispose()` disconnects it.
- `SlicesDock` connects `trims_changed` to `_on_trims_changed`, a guarded call to
  `_refresh_source_status`. Its engine was created and connected first, so the status and the
  Save and Export buttons see the re-preparation already running.
- The ParaView export and a surface build reuse the panel engine only when
  `is_prepared and not has_live_task`. After a trim that engine is either re-preparing or holds
  the trimmed lines, which carry `trace_index`, so `place_picks` leaves out a pick on a trimmed
  trace.

**Tests**
- `test_plugin_trim_products.py`:
  - `test_a_trim_through_the_session_reprepares_slices_and_undo_brings_them_back` replaces
    `test_a_trim_edit_reprepares_slices`. It goes through `session.trim` and checks that a
    re-preparation starts, the column counts, that `trace_index` leaves out 20–30 and that the
    sentinel leaves the cube. Then `undo_trim` brings the columns and the sentinel back.
  - `test_a_kept_row_does_not_reprepare_slices`.
  - `test_a_paraview_pick_on_a_trimmed_trace_is_left_out_after_a_session_trim` prepares the
    panel engine for the export's source and places picks on traces 5, 25 and 40 through
    `export.fill` and `place_picks`. After `session.trim` the pick on 25 is None, and after Undo
    it is back.
- `test_plugin_slices_dock.py::test_a_trim_re_prepares_and_the_buttons_wait_for_it`.
- `test_plugin_surface_layers.py::test_a_trim_relabels_its_surface_stale_on_the_map`: the label
  gains `(stale)` after the trim and loses it after Undo.

**RED** (before the fix):
- `AssertionError: a trim did not start a re-preparation` (`engine.is_running` was False).
- `AssertionError: a pick on a trimmed trace reached the export`, with
  `PlacedPick(... trace=25 ...)`.
- The dock test failed on `dock.engine.is_running`, and the surface layer test failed with
  `spin_until(...)` False.
- With the engine fix in and only the dock slot reverted, the dock test still failed on
  `assert not dock.save_button.isEnabled()`, so the slot is needed.

**GREEN**: `17 passed, 258 deselected` (the `-k trim` selection over the three files).

## I1: the Add step dialog raised on a trimmed line

Commit `7d7921be`.

**Change**: the probe is `self.radargram.compact(np.array([0]))`, built inside the `try`. It
used to be cut by hand and built outside the `try`.

**Test**: `test_plugin_param_form.py::test_add_step_dialog_validates_on_a_trimmed_line`.
There is no `test_plugin_add_step*.py`; the dialog's tests live in `test_plugin_param_form.py`.

**RED**: `ValueError: trace_index needs one number per trace: 15 for 1 traces`. **GREEN**:
`64 passed`.

## I2: `_show_all_trimmed` kept a stale `self.image`

Commit `c1f7305b`.

**Change**: `_show_all_trimmed` sets `self.image = None` and calls
`self.gain_strip.set_headroom(None)`. Both callers already handle None:
- `_display_changed` returns early when `self.image is None`.
- `_push_headroom` clears the band when there is no image.
- `_render` builds a new `RadargramImage` when `self.image is None`, so Undo draws again.

**Test**: `test_plugin_profile_trims.py::test_every_trace_trimmed_shows_the_message` now:
1. gives the gain strip a band;
2. trims every trace through `session.trim`;
3. asserts that `dock.image` and the strip's headroom are None;
4. moves the gain slider and the colormap, and asserts that the view still has no image and
   still shows the message;
5. after `undo_trim`, asserts that the image and the band are back.

**RED**: `assert <RadargramImage ...> is None` (`dock.image`). **GREEN**: `15 passed`.

## M1: Trim on a suggestion could trim only part of it

Commit `1020904d`.

**Change**
- New pure helper `nsgeo.model.add_trim_pieces(trims, new)`. It adds every part of `new` that
  the clip leaves, each as its own row with `new`'s kind and reason. `add_trim` and
  `add_trim_pieces` share a private `_clipped` helper.
- `add_trim` keeps its contract and its tests.
- `SiteSession.trim` uses `add_trim_pieces`.
- Added to `__all__` and to the core README's table.

**Tests**
- Core, `test_trim.py`:
  - `test_add_trim_pieces_keeps_every_side_of_a_split`: 10–40 over Yours 20–24 gives spin
    10–19, Yours 20–24 and spin 25–40.
  - `..._across_two_trims_makes_three_pieces`.
  - `..._is_add_trim_without_a_split`.
- QGIS, `test_plugin_trim_session.py::test_trimming_a_suggestion_that_straddles_a_trim_trims_both_sides`
  uses the service's suggestion 10–40 over Yours 20–24. The trims come out as spin 10–19,
  Yours 20–24 and spin 25–40, the suggestion is gone, and no trace in 10–40 is kept.

**RED**:
- Core: a collection error (`add_trim_pieces` could not be imported).
- QGIS: `At index 0 diff: Trim(first=20, last=24, kind='yours') != Trim(first=10, last=19, kind='spin', ...)`;
  `Right contains one more item: Trim(first=25, last=40, ...)`.

**GREEN**: core `14 passed`; trim session and trim mode `36 passed`.

## M3: the guide said only the open line's trimmed stretches are dashed

Commit `f75aa869`. `docs/guide/getting-started.md` now says: "On the map, every line's trimmed
stretches are dashed, whichever line is open." That matches `SiteLayers.refill_trimmed`. This was
a documentation change only, so there is no test.

## M4: no grey "n trimmed" badge before suggestions were computed

Commit `f75aa869`.

**Change**: in `SurveyDock._badge_for`, while Trim is on, a line with no undecided suggestions
that has trims shows `{n} trimmed` in grey, whether or not its suggestions have come in.

**Test**: `test_plugin_trim_map.py::test_badge_reads_n_trimmed_before_the_suggestions_are_measured`.
The service's `suggestions` is patched to return None. A line with two trims reads
`2 trimmed` in grey, a line with no trims reads empty, and turning Trim off clears the badge.

**RED**: `AssertionError: assert '' == '2 trimmed'`. **GREEN**: `10 passed`.

## E1: a trim's edge drag stopped at kept and suggested rows

Commit `8434379d`.

**Change**: in `ProfileView._start_edge_drag`, a row whose state is `trimmed` takes its bounds
from other `trimmed` rows only. A suggestion's own edge drag is unchanged and still stops at any
row. The module docstring says so.

**Tests**, in `test_plugin_trim_mode.py`:
- `test_edge_drag_snaps_to_whole_traces_and_stops_at_a_neighbour` had asserted the old
  behaviour: a trim stopped at the suggestion and gave `Trim(30, 49)`. It now trims the narrowed
  suggestion first (20–25), then drags the 35–49 trim left, and checks that it stops at the
  neighbouring trim with `Trim(26, 49)`.
- New: `test_a_trims_edge_passes_kept_and_suggested_rows`. With the suggestion kept, then with
  it undecided, dragging the 40–49 trim's left edge to 10 gives `Trim(10, 49)` both times.

**RED**: `Trim(first=30, last=49, ...) != Trim(first=10, last=49, ...)` (it stopped at the kept
row). **GREEN**: `21 passed`.

## Verification

- **QGIS, default tier**, 21 files: param_form, paraview_dialog, paraview_export,
  processing_dock, profile_dock, profile_trims, profile_view, session, site_engine, slices_dock,
  slices_engine, surface_build, surface_layers, surfaces_dock, surfaces_membership,
  surfaces_walk_site, survey_dock, trim_map, trim_mode, trim_products and trim_session.
  Result: `1487 passed, 2 skipped in 579.47s`.
- **QGIS, the same files with `-m real_data`**: `34 passed, 2 skipped, 1453 deselected in 28.39s`.
  Both skips are in `test_plugin_surfaces_walk_site.py`: "no M16 walkthrough site in
  tests/data/local".
- **Core + pure, in full**: `2357 passed, 11 skipped, 3 xfailed in 356.33s`.
- **Lint**: `ruff check .` gives "All checks passed!", and `ruff format --check .` gives "342
  files already formatted".
- **Types**: `mypy ... packages/nsgeo-core/src/nsgeo` gives "Success: no issues found in 60
  source files".
- No test process is left running.

## Concerns

1. **Cost.** A trim re-prepares the whole grid of the line, as a move does. The engine keeps no
   per-line cache. Several trims in quick succession each cancel and restart the preparation. In
   site scope, each trim clears that grid's engine and queues it again. This is correct, but the
   Slices panel can stay busy while someone works through a line in Trim mode. Re-preparing only
   the changed line would need a per-line prepared cache. That is a separate change.
2. **`SiteSession.trim` now adds pieces for a drag of your own too.** A drag across an existing
   trim becomes two `Yours` rows, one each side, and Undo removes one of them. The spec only
   says the overlap is clipped off the new row, so this is allowed, but the strip shows more
   rows than before.
3. **E1 covers a trim's edge only.** A suggestion's edge still stops at kept and trimmed rows,
   as before. Spec §5.1 does not say what a suggestion's edge does.
4. **The spec's map wording.** §4.1 ("the open line is drawn dashed over trimmed stretches")
   still says only the open line. M3 changed the guide to match the code, but not the spec.
