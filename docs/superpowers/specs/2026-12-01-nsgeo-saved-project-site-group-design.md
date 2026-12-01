# A saved QGIS project's copy of the site group (#78)

**Size:** a small change (S). `layers.py` only, plus QGIS-tier tests.

## Why

A `.qgz` saved with a site open keeps that site's "nsgeo · <site>" group and
its tables. Read back in, those copies are never refreshed, never styled, and
outlive `close_site`; opening the site (or the next refresh, within a session)
adds a second group with a second set of tables. Two `lines` layers is what
#65 cause 1 described.

## What changes

1. **Take over a restored group.** When `ensure_tables` has no live group, it
   first looks through the Layers panel for this site's stale table copies:
   any vector layer whose `ogr` source decodes
   (`QgsProviderRegistry.decodeUri`) to this site's GeoPackage (paths
   compared resolved) with a `layerName` in `TABLES`, not one of the live
   layers in `self.layers`. The first such layer's group, in tree order, at
   any depth, is taken over: it keeps its name and place, is stamped with a
   fresh `_GROUP_TOKEN`, and becomes `self._group`. A copy sitting at the
   root (no group) is still dropped, but nothing is taken over; a new group
   is made as before.
2. **Drop every stale copy**, wherever it sits, before the tables are
   prepared (so a picks rebuild never runs under a stale copy). The live
   tables then open into the taken-over group in `LEGEND_ORDER`, above
   anything else in it.
3. **Edit-mode rule (decided, Q1 a).** A stale copy with unsaved edits has its
   edits committed first (it is the same GeoPackage table, so they are real
   picks), then it is dropped. If the commit fails it is left in place and
   the failure is logged at Critical. Never removed with edits in its buffer.
4. **Refresh on read (decided, Q2 a).** `SiteLayers` listens to
   `QgsProject.readProject`; with a site open it refreshes at once, so a
   project read mid-session is taken over on read, not on the next change.
5. **Everything else in a restored group is left alone**: exported GeoTIFFs,
   the user's own layers, other groups. `detach` removes the taken-over group
   as it removes the live one today.

## Approaches considered

- **Take over the restored group** (chosen; the issue's fix): keeps where the
  user had put the group and anything they kept in it.
- **Remove the restored group, make a new one**: loses exported GeoTIFFs and
  the user's placement. Rejected by the issue.
- **Leave stale copies, only avoid a second group**: still two `lines`
  layers, the bug itself.

## Tests (QGIS tier, written first, shown failing)

- Read a project saved with the site open: one group, exactly the site's
  tables once each, at the restored group's position.
- Clear the project, open the site again, read the file: the same.
- A GeoTIFF (any layer) in the restored group survives the takeover.
- `detach` after a takeover: no nsgeo group left.
- A restored `picks` copy in edit mode: its edits reach the GeoPackage and
  the live `picks` layer; if the commit fails, the copy stays and a
  Critical is logged.
