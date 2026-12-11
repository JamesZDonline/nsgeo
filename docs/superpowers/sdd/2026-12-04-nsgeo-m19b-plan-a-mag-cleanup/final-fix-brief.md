# M19b Plan A: final-review fix wave (one commit or a few, base 33dbc0a6)

The whole-branch review found the issues below. Fix all of them in this one wave. Each item gives its file:line, what is wrong, and the fix. Copy text where it is given.

1. **Despike window unbounded** (packages/nsgeo-core/src/nsgeo/mag/steps.py:179, :195). The window in readings, `w = round(window_m × rpm) | 1`, has no cap, so time and memory grow with w: about 3.5 s and 231 MB at 125 m on one 60×240 grid, and roughly 30 s and 2 GB at a typed 1000. It runs on the GUI thread, twice per change.
   - Fix: clamp `w = min(w, 2*n - 1)`, where n is the readings per traverse. The result is unchanged, since a window that wide already covers the whole traverse.
   - Give `window_m` a `max` of 10.0 m in its ParamSpec, so the form refuses absurd values.
   - Tests:
     - a window of 1000 m runs in under 1 s on a 60×240 array and gives the same output as `2*n-1` readings;
     - `build_step("mag_despike", window_m=11.0)` raises ValueError.

2. **Destripe note wrong** (steps.py:140). One-sensor parallel reads "1 groups moved -3.69 to -3.69 nT". With one group empty it reads "4 groups moved …; 1 left alone" when only 3 moved.
   - Fix: count only the groups that moved. Use the singular for one ("1 group moved -3.69 nT", "1 traverse moved …"), and a single value when lo == hi (`f"{n} groups moved {v:+.2f} nT"`). Keep `"; {m} left alone (no readings)"`.
   - Update the existing note tests, and add the one-group and empty-group cases.

3. **Difference stays ticked after the file is removed** (packages/nsgeo-qgis/nsgeo_qgis/plugin.py:606-608). With Difference on, removing the grid's file makes the map fall back, but the page's Difference button stays ticked (and greyed). After a re-import it shows ticked while the map shows the result.
   - Fix: also connect `session.mag_changed` to `_untick_mag_difference`. It unticks only when `not mag_dock.difference_on()`, as for the other signals.
   - Test: Difference on, `remove_mag_file`, then `diff_button` is unticked.

4. **Export while Difference is on** (packages/nsgeo-qgis/nsgeo_qgis/ui/mag_dock.py:198). The tooltip says "Write the map shown", but while Difference is on, `export_map()` writes the cleaned view, not the difference shown.
   - Fix (controller ruling R5): turn Export GeoTIFF… off while Difference is on, with the tooltip `"Turn Difference off to export the map."`. Put the normal tooltip back when Difference goes off.
   - Test: Difference on, then the export button is disabled with that tooltip; off, then enabled again.

5. **`has_mag` ignores `mag_presets`** (packages/nsgeo-core/src/nsgeo/project.py:461). A site that keeps mag presets but no mag grid saves at schema ≤ 4, and an older build would drop the presets.
   - Fix: add `or bool(site.mag_presets)`.
   - Test in test_project.py: a site with only a mag preset saves at MAG_SCHEMA_VERSION.

6. **Docs.**
   - The guide's "Clean up a grid" paragraph (docs/guide/getting-started.md, Step 11) should also say:
     - **Balance** chooses sensor-and-direction groups (the default) or each traverse, and each traverse also erases features that run along the traverses;
     - **Difference** shows on the Mag map what the selected step removed.
   - Reword "evens out the traverse-to-traverse steps" so it describes the default groups mode: it evens out the stripes left by each sensor and walking direction.
   - Destripe's `by` ParamSpec help (steps.py:114) should warn that "traverses" also erases features running along the traverses.
   - The core README's `MagFile` row (packages/nsgeo-core/README.md:54) should give `local_points(grid, readings=None)`.
   - Add a line to steps.py's module docstring: these steps run on the GUI thread; `_nanmedian` uses `warnings.catch_warnings`, which is process-global, so use a mask-based median before running them on a worker thread.

7. **Stale comments.**
   - The `_drawn` comment (mag_dock.py:~113) says a 3-tuple; it is now 4.
   - The `_drawn_changed` docstring should mention changed steps.
   - The mag_engine.py module docstring's cache key should list `steps` and `difference`.

8. **Plan's named test case missing.** In test_project.py::test_a_step_of_the_other_instrument_is_left_out_with_a_note:
   - add `mag_zero` in a **line's stack**, and assert it is left out with the note;
   - replace the weak `[...][0] == "mag_zero"` check with a comparison of the whole repaired list.

Covering tests to run:
- packages/nsgeo-core/tests/test_mag_steps.py, test_mag_real_files.py (with -rs, no skips) and test_project.py;
- QGIS test_plugin_mag_steps_page.py, test_plugin_mag_dock.py and test_plugin_mag_export.py;
- the pure tier;
- ruff check, ruff format --check, and the CI mypy command.
