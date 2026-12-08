### Task 3: Export GeoTIFF… and exports above the mag map

**Files:**
- Create: `packages/nsgeo-qgis/nsgeo_qgis/mag_export.py`. It holds `write_mag_geotiff`, which calls `slice_export.write_north_up`.
- Modify:
  - `nsgeo_qgis/export_style.py`: `write_style(..., centre: float = 0.0)` passed to `apply_renderer`.
  - `nsgeo_qgis/slice_layer.py`: `insert_above(group, layer, anchor)`, used by `SliceLayer`'s anchoring (Q11).
  - `nsgeo_qgis/mag_engine.py`: `MAG_EXPORT_MAX_PIXELS`, and keyword `max_pixels`/`max_covered` on `mosaic`, defaulting to today's values.
  - `nsgeo_qgis/ui/mag_dock.py`: the `Export GeoTIFF…` button, the `export_requested` signal, and `export_map() -> MagMosaic | None`.
  - `nsgeo_qgis/plugin.py`:
    - `_export_mag`;
    - `_add_export_layer(..., centre: float = 0.0)`;
    - `_add_exported_layer` uses `insert_above(group, layer, self.mag_layer.layer)` (Q11).
  - `README.md`: the Copy's two edits.
  - `docs/guide/getting-started.md` (Step 10: exporting the mag map; drop "not built yet" for export and destagger).
- Test:
  - `tests/qgis/test_plugin_mag_export.py` (new);
  - `tests/qgis/test_plugin_export_style.py`;
  - `tests/qgis/test_plugin_slice_layer.py`;
  - `tests/pure/test_pure_mag_engine.py`;
  - `tests/pure/test_release_docs.py` only if it pins the README line.

**Interfaces:**
- Consumes: `MagEngine.mosaic`, `MagMosaic` (`array`, `lattice`, `grids`, `centre()`, `limit()`), `MagSettings`, `MAG_STRETCH_PERCENTILE` (Plan A); `slice_export.write_north_up`, `ExportBand`; `Plugin._add_export_layer`, `_add_exported_layer`; `SliceLayer.above`.
- Produces:

```python
# nsgeo_qgis/mag_engine.py
MAG_EXPORT_MAX_PIXELS: int = 100_000_000
def mosaic(self, items, settings, *, max_pixels: int = SITE_MAX_PIXELS,
           max_covered: int = SITE_MAX_COVERED_PIXELS) -> MagMosaic | None: ...

# nsgeo_qgis/mag_export.py
def write_mag_geotiff(path: Path, mosaic: MagMosaic, settings: MagSettings) -> None: ...
    # one float32 band "Magnetic gradient (nT)", NaN nodata, the Copy's metadata;
    # ValueError("too large") is the caller's job (export_map refuses first)

# nsgeo_qgis/slice_layer.py
def insert_above(group: Any, layer: Any, anchor: Any | None) -> None: ...
    # directly above anchor's node when it is in group, else at the bottom

# nsgeo_qgis/ui/mag_dock.py
export_requested = pyqtSignal()
def export_map(self) -> MagMosaic | None: ...   # the shown scope at the panel's cell with the
                                                # export limits; None when nothing is shown;
                                                # ValueError with the Copy's "too large" text
```

- [ ] **Step 1: Write the failing tests.**
  - `test_plugin_mag_export.py`, on `mag_site` through the plugin. Stub the save dialog the way existing export tests do; read bands with `plugin_testing.read_bands`.
    - `test_exporting_this_grid_writes_one_band_in_nt`:
      - one float32 band described `Magnetic gradient (nT)`;
      - the values equal `dock.export_map().array` with NaN preserved;
      - the geotransform equals the lattice's;
      - the metadata has `NSGEO_INSTRUMENT=mag` and `NSGEO_GRIDS=M1`;
      - a layer named after the file is added with a `.qml` beside it;
      - the message is `"Exported mag-M1.tif."`.
    - `test_the_style_follows_the_panel` checks two cases:
      - with nsgeo colours, the renderer's min and max are centre ± limit;
      - with own colours, the user's style is written.
    - `test_exporting_over_a_shown_file_asks_then_replaces_the_layer` (Review Focus 4): with `answer_modal`, No leaves the old file's bytes and layer; Yes leaves exactly one layer reading the path, holding the new values.
    - `test_an_export_lands_above_the_mag_layer` (Review Focus 5): a GPR slice export (the existing `_add_export_layer` path) and a mag export both sit above `Mag (live preview)` in the site group.
    - `test_a_map_too_large_is_refused`: monkeypatch `MAG_EXPORT_MAX_PIXELS` small; the message is exact and nothing is written.
    - `test_export_is_disabled_with_nothing_drawn`.
  - `test_plugin_export_style.py`: `test_a_centre_shifts_the_exported_ramp`. Without `centre`, the existing style tests pass unchanged.
  - `test_plugin_slice_layer.py`: `test_insert_above_places_directly_above_or_at_the_bottom`. The existing anchoring tests pass unchanged.
  - `test_pure_mag_engine.py`: `test_mosaic_takes_export_limits`.
- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement.** Do the engine limits and `insert_above` first, then `write_style` centre and `write_mag_geotiff`, then the dock and plugin wiring, then README and the guide.
- [ ] **Step 4: Run** the touched QGIS files plus `test_plugin_slice_export.py` and `test_plugin_site_export.py` (GPR exports unchanged), the core + pure tier, lint and types. All green.
- [ ] **Step 5: Commit and push.** `feat(mag): export the mag map as a GeoTIFF; exports sit above the mag map (M19a)`.

---

