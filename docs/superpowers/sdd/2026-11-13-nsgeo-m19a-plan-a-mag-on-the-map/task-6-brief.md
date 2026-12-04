### Task 6: The Mag panel and the Mag (live preview) layer (plugin)

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/mag_engine.py` (Qt-free; add it to the mypy list in `ci.yml`)
- Create: `nsgeo_qgis/ui/mag_dock.py`
- Modify: `nsgeo_qgis/slice_layer.py`:
  - `MAG_LAYER_NAME = "Mag (live preview)"`;
  - a `centre: float = 0.0` keyword on `build_shader`, `apply_renderer` and `SliceLayer.update_north_up`;
  - the renderer key gains the centre;
  - for a bipolar palette `lo, hi = centre - limit, centre + limit`. Unipolar ignores the centre.
- Modify: `nsgeo_qgis/own_colours.py`: `seed_style(..., centre: float = 0.0)`, with the same rule.
- Modify: `nsgeo_qgis/plugin.py`:
  - `self.mag_dock` and `self.mag_layer = SliceLayer(self.layers)`;
  - `addDockWidget(Right)`, `self.docks`, then hidden at start-up (P14);
  - `("Mag", self.mag_dock)` in `_build_panels_menu`'s `named` tuple;
  - `_on_mag_map_changed`;
  - mag symbology and own-style slots, modelled on `_open_slice_symbology` and `_on_own_style_changed`;
  - `SurveyDock.mag_grid_selected` connected to `mag_dock.show_grid`;
  - `MagImportDialog.imported` connected to show the dock on the first imported grid;
  - `site_closed` clears the mag layer;
  - `unload` disposes of the mag layer.
- Modify: `docs/guide/getting-started.md`:
  - the toolbar table gains `Import mag…`;
  - the panels section names the Mag panel. Grep for links to `#2-the-toolbar-and-the-four-panels` before renaming that heading;
  - a new `### Step 10: Magnetometer grids` after Step 9 covers the setup at import, missing data, the Mag panel and colours. It says that exporting the mag map and destaggering mag traverses are not built yet.
- Test:
  - `packages/nsgeo-qgis/tests/pure/test_pure_mag_engine.py` (new);
  - `tests/qgis/test_plugin_mag_dock.py` (new);
  - `tests/qgis/test_plugin_slice_layer.py`;
  - `tests/qgis/test_plugin_panels_menu.py`: `test_the_panels_button_drops_down_the_four_panels_then_the_layouts` becomes five panels, named accordingly.

**Interfaces:**
- Consumes:
  - from Task 3: `grid_map`, `mosaic`, `display_centre` and `DEFAULT_CELL_M`;
  - from Task 4: the session's mag API, `mag_changed`, `grids_changed`, `site_opened`, `site_closed`, `slice_colours("mag")` and `set_slice_colours("mag", …)`;
  - the existing `SliceFinish`, `FinishPanel`, `busy_cursor`, `SITE_MAX_PIXELS`, `SITE_MAX_COVERED_PIXELS`, `PercentileClip` and `limit_over_slices`.
- Produces:

```python
# nsgeo_qgis/mag_engine.py
MAG_STRETCH_PERCENTILE: float = 95.0
DEFAULT_MAG_FINISH = SliceFinish(method="kriging", max_distance_spacings=0.75)
@dataclass(frozen=True)
class MagSettings:
    cell: float = DEFAULT_CELL_M
    finish: SliceFinish = DEFAULT_MAG_FINISH
@dataclass(frozen=True, eq=False)
class MagMosaic:
    array: np.ndarray            # (H, W) float32, NaN nodata
    lattice: SiteLattice
    grids: tuple[str, ...]       # drawn, in site order
    left_out: tuple[str, ...]    # in another CRS (P11)
    def centre(self) -> float: ...   # display_centre(array)
    def limit(self) -> float: ...    # limit_over_slices((array - centre,), PercentileClip(MAG_STRETCH_PERCENTILE))
class MagEngine:
    def __init__(self, *, max_entries: int = 32) -> None: ...
    def grid_map(self, mag: MagFile, grid: Grid, settings: MagSettings) -> tuple[CubeFrame, np.ndarray]: ...
        # cached on (mag object, file size and mtime_ns, grid geometry and crs, settings);
        # finish = settings.finish.in_metres(mag.setup.spacing_m) (P15)
    def mosaic(self, items: Sequence[tuple[MagFile, Grid]], settings: MagSettings) -> MagMosaic | None: ...  # None for no items
    def clear(self) -> None: ...

# nsgeo_qgis/ui/mag_dock.py
class MagDock(QgsDockWidget):
    map_changed = pyqtSignal()
    symbology_requested = pyqtSignal()
    error = pyqtSignal(str)
    def __init__(self, session: SiteSession, parent: QWidget | None = None): ...
    def scope(self) -> str: ...                       # "grid" | "site"
    def set_scope(self, scope: str) -> None: ...
    def show_grid(self, grid_id: str) -> None: ...    # sets the Grid combo; the scope is unchanged
    def settings(self) -> MagSettings: ...
    def palette(self) -> str: ...                     # default "grey_black_high" (P12)
    def current_map(self) -> MagMosaic | None: ...
    def status(self) -> str: ...
    def subtitle(self) -> str: ...
    def refresh(self) -> None: ...                    # recompute under busy_cursor when visible, then emit map_changed
    def own_colours_on(self) -> bool: ...             # session.slice_colours("mag")
    def own_style(self) -> str | None: ...
    def set_own_style(self, text: str) -> None: ...
```

**Behaviour:**
- **What is drawn.**
  - This grid draws the Grid combo's grid, which lists mag grids only.
  - Whole site draws every mag grid holding a file (P11).
  - Changes to the cell and the finish are debounced by 120 ms, as in the Slices panel.
- **Remembering choices.**
  - Each user change writes `session.set_mag_view(...)`: scope, grid, cell, finish fields and palette.
  - `site_opened` restores them.
- **Redraws.** These all call `refresh`: `mag_changed`, `grids_changed`, the site opening or closing, and showing the dock.
- **Drawing the layer.** `_on_mag_map_changed` does one of two things:
  - It clears the layer when `current_map()` is None.
  - Otherwise it calls `mag_layer.update_north_up(m.array, m.lattice.geotransform, m.lattice.crs, limit=m.limit, centre=m.centre(), colormap_name=dock.palette(), unipolar=False, subtitle=dock.subtitle(), name=MAG_LAYER_NAME, own=dock.own_colours_on(), own_style=dock.own_style())`.

- [ ] **Step 1: Write the failing tests.**
  - `test_pure_mag_engine.py`, with synthetic files written by a local helper:
    - `test_a_grid_map_is_computed_once_per_settings`: the same array object comes back for the same inputs, and a new one after the cell changes.
    - `test_a_replaced_file_is_mapped_afresh`.
    - `test_a_grid_in_another_crs_is_left_out`.
    - `test_no_items_is_no_mosaic`.
    - `test_the_limit_is_the_95th_percentile_about_the_median`.
  - `test_plugin_slice_layer.py`:
    - `test_a_centre_shifts_the_palette_range`: the renderer's classification min and max are `4 - 3` and `4 + 3`.
    - `test_own_colours_seed_around_the_centre`.
  - `test_plugin_mag_dock.py`, on `mag_site`:
    - `test_this_grid_draws_the_chosen_grid_on_the_mag_layer`: the layer is named `Mag (live preview)`, its extent covers M1, and it is in the site's layer group.
    - `test_whole_site_draws_every_mag_grid_holding_a_file_and_no_gpr_grid`.
    - `test_the_default_colours_centre_on_the_median`.
    - `test_own_colours_are_kept_in_the_mag_scope`.
    - `test_cell_and_finish_changes_redraw_and_are_remembered`: save, reopen, and the dock restores them.
    - `test_editing_a_mag_grid_moves_its_map`: `replace_grid` with a new origin moves the layer's extent by the same amount.
    - `test_an_empty_mag_grid_draws_nothing_and_says_why`: `M2` with This grid. There is also a site with no mag at all. In both cases the exact statuses show and no layer is left drawn.
    - `test_a_grid_in_another_crs_is_left_out_and_named`.
    - `test_importing_shows_the_mag_panel_on_the_imported_grid`.
    - `test_a_real_grid_draws`: example1 on a 30 × 30 m mag grid. It skips when the files are absent; check that it ran.
  - `test_plugin_panels_menu.py`: the five-panel version of the existing test.
- [ ] **Step 2: Run the new and modified files and watch them fail.**
- [ ] **Step 3: Implement** `mag_engine.py`, then the centre in `slice_layer` and `own_colours`, then `MagDock`, then the plugin wiring, then the guide.
- [ ] **Step 4: Run the touched QGIS test files, the core + pure tier, lint and types.** All green.
- [ ] **Step 5: Commit and push.** `feat(mag): the Mag panel and the Mag (live preview) layer (M19a)`.

---

