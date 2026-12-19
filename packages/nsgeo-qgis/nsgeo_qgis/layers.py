"""The site GeoPackage: one file, several tables, four rules.

1. Regenerate per table, never per file: rebuilding `lines` truncates and
   refills that table; the file is never deleted, so picks survive and
   Windows file locks never bite. Nor does this module rename, move or copy
   it as a single file: SQLite's `-wal`/`-shm`/`-journal` sidecars would not
   follow it (#23; `session_parts/geopackage_file.py`'s `resolve_package` is the
   one guarded rename, behind its `sqlite_journals`).
2. All writes go through the loaded QGIS layer's data provider, never a
   second OGR handle on a package QGIS already has open.
3. Derived tables (grids, lines, marks) are read-only in QGIS; the survey
   JSON is the source of truth for geometry. Picks are authored.
4. A signal slot's exception never reaches whatever emitted the signal --
   PyQt5 prints it to stderr and moves on -- so `refresh()` contains each
   table's own refill and logs a failure via `QgsMessageLog` rather than
   letting one bad table silently cancel the other two.

The package CRS is the site's CRS (pinned by its first GPS line, else the
first grid's); other grids are transformed into it on write. If that CRS
changes (or a package predates a field or table this version of `TABLES`
expects), every table the site has is rebuilt (`rtk_gaps` only while the
site has GPS lines): the derived tables are simply overwritten, since they are
fully refilled anew immediately afterward, but `picks` has no other source of
truth, so its rebuild migrates every row into a fresh table and verifies
it before ever touching the original (see `_rebuild_picks`).
"""

from __future__ import annotations

import contextlib
import json
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from nsgeo.geometry import END_LIMIT_M, Grid, TrackPlacement, measure_spacing
from nsgeo.io import DzxError, read_dzx
from nsgeo.model import Cut, Line, is_cut_key
from nsgeo.processing import retime_ns
from qgis.core import (
    NULL,
    Qgis,
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsLayerTree,
    QgsMapLayer,
    QgsMarkerSymbol,
    QgsMessageLog,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsProject,
    QgsProviderRegistry,
    QgsRendererCategory,
    QgsSingleSymbolRenderer,
    QgsSymbol,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
    QgsWkbTypes,
)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QMetaType, QObject, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor

from nsgeo_qgis.qtcompat import without_layer_flag
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.session_parts.picks import Pick
from nsgeo_qgis.surface_plan import (
    FeatureRecord,
    feature_ids,
    join_feature_ids,
    settings_json,
)
from nsgeo_qgis.ui.profile_view import PICK_COLOUR

_KIND = {
    "str": QMetaType.Type.QString,
    "int": QMetaType.Type.Int,
    "float": QMetaType.Type.Double,
}

TABLES: dict[str, tuple[Any, list[tuple[str, str]]]] = {
    "grids": (
        QgsWkbTypes.Type.Polygon,
        [
            ("grid_id", "str"),
            ("azimuth", "float"),
            ("size_x", "float"),
            ("size_y", "float"),
            ("default_spacing", "float"),
            ("velocity_json", "str"),
        ],
    ),
    "lines": (
        QgsWkbTypes.Type.LineString,
        [
            ("line_key", "str"),
            ("grid_id", "str"),
            ("label", "str"),
            ("axis", "str"),
            ("offset_m", "float"),
            ("start_along_m", "float"),
            ("direction", "int"),
            ("n_traces", "int"),
            ("length_m", "float"),
            ("antenna", "str"),
            ("file_name", "str"),
            # M17a (P12): "tape" or "gps". The tape-only fields above are NULL
            # for a GPS line; `without_rtk_m` is its bridges' metres (NULL on
            # a tape line).
            ("placed_by", "str"),
            ("without_rtk_m", "float"),
        ],
    ),
    "marks": (
        QgsWkbTypes.Type.Point,
        [("line_key", "str"), ("scan", "int"), ("kind", "str"), ("name", "str")],
    ),
    # M15 (cut spec §4.8): drawn from `Site.cuts`, so read-only like the other
    # derived tables. A cut's vertices are grid metres, so it follows its grid.
    "cuts": (
        QgsWkbTypes.Type.LineString,
        [("cut_key", "str"), ("name", "str"), ("grid_id", "str"), ("length_m", "float")],
    ),
    # M17a (P12): one feature per bridge of a GPS line, plus one per end run
    # over END_LIMIT_M, along the line's own trace positions.
    "rtk_gaps": (
        QgsWkbTypes.Type.LineString,
        [
            ("line_key", "str"),
            ("kind", "str"),
            ("first_trace", "int"),
            ("last_trace", "int"),
            ("metres", "float"),
        ],
    ),
    "picks": (
        QgsWkbTypes.Type.Point,
        [
            ("line_key", "str"),
            ("trace", "int"),
            ("distance_m", "float"),
            ("time_ns", "float"),
            # #97: the radar-clock time `time_ns` is measured from (NULL =
            # the radar clock). A migration like the M8 one below: every
            # existing row keeps its values with this NULL.
            ("zero_ns", "float"),
            ("depth_m", "float"),
            ("velocity_m_ns", "float"),
            ("stack_json", "str"),
            ("note", "str"),
            ("created", "str"),
            # M8, spec §4.2: written null now. A horizon later is an
            # ordered run of existing picks sharing a `feature_id`, so
            # adding them here -- while `picks` holds at most a handful of
            # authored rows -- costs one migration now instead of a
            # migration of real interpretations later. (With multi-membership,
            # one `seq` per pick cannot order a pick that sits in two ordered
            # features; a future ordered kind needs its own ordering.) `_ensure_table`
            # sees the field-set mismatch on any pre-M8 package and routes
            # it through `_rebuild_picks`, whose migrate-by-field-name
            # loop leaves both columns NULL on every existing row with no
            # code change needed (verified by experiment before this was
            # written, and by
            # `test_a_package_with_the_pre_m8_picks_schema_migrates_with_its_rows_intact`).
            ("feature_id", "str"),
            ("seq", "int"),
        ],
    ),
}
# `rtk_gaps` exists only while the site has GPS lines (`_has_gps_lines`).
DERIVED = ("grids", "lines", "marks", "cuts", "rtk_gaps")

# M16 B (spec §4 call 8): the site's authored features -- surfaces now, more
# kinds later. A plain attribute table with no geometry. Like `picks` it has
# no other source of truth, so nothing ever drops or recreates it and a CRS
# change leaves it alone; unlike `picks` it is never in `TABLES` (those are
# rebuilt per CRS), never in the project or the Layers panel, and edited only
# through nsgeo. Membership is the picks table's own `feature_id` column.
FEATURES = "features"
FEATURES_SPEC: list[tuple[str, str]] = [
    ("feature_id", "str"),
    ("name", "str"),
    ("grid_id", "str"),
    ("kind", "str"),
    ("settings_json", "str"),
    ("created", "str"),
]


@dataclass(frozen=True)
class PickRow:
    """One committed `picks` row: its fid, the pick, and its map position in
    the package CRS (None for a row with no geometry)."""

    fid: int
    pick: Pick
    point: tuple[float, float] | None


@dataclass(frozen=True)
class PickSnapshot:
    """A `picks` row as `SiteLayers.take_pick` took it out (#36): its fid, the pick read
    from it, every attribute by field name (all but `fid`, raw, so a column the user
    added in QGIS comes back too) and its geometry as WKB (None for a row with none)."""

    fid: int
    pick: Pick
    attributes: dict[str, Any]
    geometry_wkb: bytes | None


# #68: the tables top to bottom in the site's group -- points over lines over
# grid outlines, so a pick or mark on a line is never drawn under it. The
# slice preview and exported GeoTIFFs join below them. A name here is where
# the table goes when the site has it: `rtk_gaps` only with GPS lines.
LEGEND_ORDER = ("picks", "marks", "cuts", "rtk_gaps", "lines", "grids")

# Trim traces on the map (#241, spec C7): derived scratch layers over the same vertices as
# `lines`, so the line layer keeps one vertex per original trace. Never saved.
TRIMMED_LAYER_NAME = "nsgeo trimmed traces"
SUGGESTED_LAYER_NAME = "nsgeo trim suggestions"
TRIMMED_COLOUR = "#404040"
SUGGESTION_COLOUR = "#e08a00"  # the profile's suggestion outline

# One colour for every cut, and none of the grid colours (cut spec §4.8).
CUT_COLOUR = "#e6550d"

# M17a (P12): a line with no grid, and the stretches of a GPS line placed with
# no RTK fix. Neither is a grid colour or the cut colour.
NO_GRID_COLOUR = "#636363"
RTK_GAP_COLOUR = "#e377c2"

# Dragging a group in the Layers panel does not move the node:
# QgsLayerTreeModel serialises it, builds a new node at the drop and deletes
# the original (verified by probe on QGIS 3.44), so a held reference dangles
# after any drag. Each group SiteLayers makes carries a fresh token under this
# custom property, which the copy keeps, and `SiteLayers.group` finds the live
# node by it.
_GROUP_TOKEN = "nsgeo/site_group"

# #66 walkthrough: zoomed out, thin dashed lines a few pixels apart merge into
# a moire pattern over the slice, from about 1:400 at 0.5 m spacing by the
# user's eye (lines about 4.7 px apart on a 96 dpi screen). Lines and their
# marks hide beyond this scale denominator per metre of the finest line
# spacing among the lines: each line's grid's default spacing (tape or GPS
# alike), and for GPS lines in no grid the spacing measured from their tracks
# (see `_hide_when_lines_crowd`).
HIDE_LINES_BEYOND_SCALE_PER_M = 800.0

GRID_COLOURS = ["#2f6fb2", "#c0392b", "#27ae60", "#8e44ad", "#d35400", "#16a085"]

# M5 follow-up (Finding 2): a grid's outline used to share its lines'
# colour (both indexed by the grid's position in `site.grids`), which is
# useless with the common case of a single grid. Offsetting the outline's
# index by half of `GRID_COLOURS` puts a grid's outline and its own lines
# at opposite ends of the 6-colour palette -- the maximum separation
# available -- while keeping the two associated by position. Consequence,
# examined rather than left implicit: with 6 colours and an offset of 3, a
# fourth grid's outline reuses the first grid's *line* colour. Lines and
# grids are different layers with different geometry types (LineString vs.
# Polygon) rendered as visually distinct symbols (thin dashed lines vs. a
# solid unfilled outline) regardless of hue, so a same-hue collision between a
# 4th grid's outline and the 1st grid's lines is not the same confusion
# this fix removes (a layer's own outline vs. its own lines) and is
# accepted.
_GRID_OUTLINE_OFFSET = len(GRID_COLOURS) // 2

# Working table names for a non-destructive picks rebuild (see
# SiteLayers._rebuild_picks): the original is never dropped until a
# verified copy exists under _PICKS_REBUILD.
_PICKS_REBUILD = "picks__rebuild"
_PICKS_BACKUP = "picks__before_rebuild"

# Finding A (M8 acceptance walkthrough fix wave): the picks layer's own
# live-edit and commit/rollback signals -- see SiteLayers._bind_picks_signals
# for the full reasoning. Before this, `session.picks_changed` was emitted
# from exactly one place (`Picks.add_pick`), so a delete, move, add or
# rollback made through QGIS's own editing tools was invisible to the
# profile until an unrelated `add_pick` happened to force a refresh -- the
# defect the author hit ("if I selected a point and deleted it and hit
# save, the pick stayed visible... until I made another pick"). The first
# four fire from the edit buffer, live, before any commit; the last two
# fire at the two ways an edit session ends. Deliberately NOT
# `repaintRequested`: it fires on every canvas repaint and every style
# change, and each one would re-read the whole picks table for nothing.
_PICKS_EDIT_SIGNALS = (
    "featureAdded",
    "featuresDeleted",
    "geometryChanged",
    "attributeValueChanged",
    "afterCommitChanges",
    "afterRollBack",
)

# Two floats this close are the same placement (line editing spec §4.4): the
# tolerance `follow_lines` compares stored picks against re-derived ones with,
# so a refresh that moves nothing writes nothing.
_SAME = 1e-9
# The same for a map position, in CRS units. At a UTM northing (about 4.3e6) one
# ulp is already 1e-9, so a point recomputed from the line's origin can differ
# from the one stored by a few ulps and would be rewritten on every refresh at
# 1e-9; a micrometre is far below anything a pick can mean and far above that
# noise. Attributes (metres, a few hundred at most) keep `_SAME`.
_SAME_COORD = 1e-6

# Sentinel returned by `_table_schema` in place of a CRS when a table by
# that name is present in the GeoPackage but `QgsVectorLayer` could not
# open it -- distinct from `None` (the table does not exist at all).
# Final review, Important 1b: the two used to collapse onto the same
# `(None, [])`, so `_ensure_table` treated "broken" exactly like "absent"
# and routed a present-but-unopenable `picks` table into
# `CreateOrOverwriteLayer`, silently destroying it. See `_table_schema`'s
# own docstring for the full defect and `_ensure_table`'s use of this for
# the fix.
_TABLE_UNREADABLE = object()


def _fields(spec: list[tuple[str, str]]) -> QgsFields:
    fields = QgsFields()
    for name, kind in spec:
        fields.append(QgsField(name, _KIND[kind]))
    return fields


def _has_style_table(conn: Any) -> bool:
    """Whether the GeoPackage behind `conn` has a `layer_styles` table yet;
    QGIS creates it on the first style saved into the package."""
    return bool(
        conn.executeSql(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'layer_styles'"
        )
    )


def _log(message: str, level: Qgis.MessageLevel = Qgis.MessageLevel.Warning) -> None:
    QgsMessageLog.logMessage(message, "nsgeo", level)


def _attr(feature: QgsFeature, name: str) -> Any:
    """The raw value of `name` on `feature`, or `NULL` if the layer's own
    field set doesn't have that field at all.

    `write_pick` already has to know this (`if name in names`) because a
    failed `_rebuild_picks` -- any of the five ways it documents itself
    as able to raise -- is caught and Critical-logged by `ensure_tables`,
    which then *continues*: the loop right after opens the still-pre-M8
    table straight into `self.layers["picks"]`, missing `feature_id`/
    `seq` entirely. Plain `feature[name]` raises `KeyError` for a field
    that isn't there; reading needs the same guard writing already has.
    """
    return feature[name] if feature.fields().indexOf(name) >= 0 else NULL


def _groups_transactions(project: Any) -> bool:
    """Whether the project's "automatic transaction groups" (or buffered groups) are on, across
    QGIS 3.40 to 4.x: `transactionMode()` where it exists, else `autoTransaction()`."""
    mode = getattr(project, "transactionMode", None)
    if mode is not None and hasattr(Qgis, "TransactionMode"):
        return bool(mode() != Qgis.TransactionMode.Disabled)
    auto = getattr(project, "autoTransaction", None)
    return bool(auto()) if auto is not None else False


def _provider_reason(provider: Any) -> str:
    """The provider's own message, or a plain reason when it gives none."""
    message = provider.error().message()
    if not message:
        # A real "database is locked" leaves error() empty and its text only in errors().
        errors = [e for e in provider.errors() if e]
        message = errors[-1] if errors else ""
    return message or "the GeoPackage refused the write (is it read-only?)"


def _clamped(coords: list[QgsPointXY], trace: int) -> QgsPointXY:
    """The point of `trace`, or of the nearest trace the line has: the trace
    index IS the vertex index, and a pick past either end sits on that end."""
    return coords[max(0, min(trace, len(coords) - 1))]


def _stage_point(
    feature: QgsFeature, point: QgsPointXY, geometry_changes: dict[int, QgsGeometry]
) -> None:
    """Queue `point` as the row's geometry unless it already sits there: the
    "write only what differs" rule of `follow_lines`, for lines and cuts alike."""
    stored = feature.geometry()
    if stored.isNull() or stored.isEmpty() or not point.compare(stored.asPoint(), _SAME_COORD):
        geometry_changes[feature.id()] = QgsGeometry.fromPointXY(point)


def _stage_fields(
    feature: QgsFeature,
    provider: Any,
    derived: list[tuple[str, float | None]],
    attribute_changes: dict[int, dict[int, Any]],
) -> None:
    """Queue each `(field, value)` that differs from the row (None writes NULL)."""
    changed = {
        provider.fieldNameIndex(name): NULL if value is None else value
        for name, value in derived
        if not _same_number(_attr(feature, name), value)
    }
    if changed:
        attribute_changes[feature.id()] = changed


def _same_number(stored: Any, value: float | None) -> bool:
    """Whether a stored numeric attribute already holds `value` (within
    `_SAME`); NULL equals only `None`."""
    if value is None:
        return bool(stored == NULL)
    return bool(stored != NULL and abs(float(stored) - value) <= _SAME)


def _as_float(value: Any) -> float | None:
    """A nullable numeric attribute. A QGIS NULL reads back as a
    `QVariant` for which `value is None` is False but `value == NULL` is
    True, so identity checks silently fail here."""
    return None if value == NULL else float(value)


def _as_str(value: Any) -> str:
    """A text attribute, with NULL flattened to the empty string. `note`
    and `stack_json` are always written, but a hand-edited row may not
    have them."""
    return "" if value == NULL else str(value)


def _as_opt_str(value: Any) -> str | None:
    """`feature_id` specifically: the raw text (a list of ids joined by ";", read with
    `surface_plan.feature_ids`), or None for NULL."""
    return None if value == NULL else str(value)


class SiteLayers(QObject):
    # #78: the site's tables were reopened by a QGIS project read, with no
    # session signal to say so. MapLink rebinds to the new layers on it.
    tables_reopened = pyqtSignal()

    def __init__(
        self,
        session: SiteSession,
        project: QgsProject | None = None,
        on_info: Callable[[str], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.project = project or QgsProject.instance()
        # Following a pick onto its line is silent on every refresh but the
        # one that opens a site; that one reports how many picks it moved,
        # through this callback, which the plugin wires to the message bar
        # (following `LineLoader.on_error`'s precedent). Default None, so
        # every existing caller behaves as before.
        self.on_info = on_info
        # True only while `_on_site_opened`'s refresh runs: the one refresh
        # that may report what following changed (line editing spec §4.4).
        self._report_follow = False
        # #317: a line whose file was found in a new place on open has a new
        # key, but its `picks` rows stay filed under the old one until a save
        # records the new path in the survey file (the owner's call), so the
        # GeoPackage and the survey file always agree. Meanwhile every pick
        # read maps an old key to the new one (`_key_of`), and a pick written
        # on such a line is filed under the old key (`_filed_key`). Old key ->
        # new key; empty unless the open site was relocated and is unsaved.
        self._unfiled: dict[str, str] = {}
        self.layers: dict[str, QgsVectorLayer] = {}
        # Depth counter: >0 while the `lines` table is being refilled, so MapLink
        # can tell a refill's selection change from the user's gesture (#57).
        self._refilling_lines = 0
        self._group: Any = None
        self._group_token = ""
        # True from `detach` until the next site opens: the layer set is torn
        # down, so a project read must not build it again. `unload()` calls
        # `detach` with the session still holding the site (#78).
        self._detached = False
        # Finding A: which `picks` QgsVectorLayer object `_on_picks_edited`
        # is currently connected to, tracked separately from
        # `self.layers.get("picks")` -- see `_bind_picks_signals` for why
        # (the same reason `MapLink._bound` is separate from its own
        # registry lookup: by the time a rebind runs, the registry may
        # already hold the NEW object, and the old one is only reachable
        # if something kept it).
        self._bound_picks: QgsVectorLayer | None = None
        # The `features` table (see FEATURES): held here, never in `layers` or
        # the project, so `detach` and `_on_layers_removed` leave it to us.
        self._features: QgsVectorLayer | None = None
        self._features_problem = ""
        # Trim traces (#241): the scratch layers for trimmed stretches and suggestion circles,
        # and the profile dock that owns the mode and the suggestions.
        self._overlays: dict[str, QgsVectorLayer] = {}
        self._trim_dock: Any = None
        session.site_opened.connect(self._on_site_opened)
        session.saved.connect(self._on_saved)
        session.site_closed.connect(self.detach)
        session.grids_changed.connect(self.refresh)
        session.lines_changed.connect(self.refresh)
        session.cuts_changed.connect(self.refresh_cuts)
        # #97: a pick keeps its sample when its line's time zero moves.
        session.stack_changed.connect(self._on_stack_changed)
        session.line_opened.connect(self._on_line_opened)
        session.line_loaded.connect(self._on_line_loaded)
        # Trimmed stretches are data, drawn whether or not Trim traces is on (#241, C7).
        session.trims_changed.connect(self._on_trims_changed)
        # A layer removed from the legend by hand (or any other code) is
        # gone from QGIS but not from the GeoPackage: drop it from our
        # registry so the next refresh reopens it, rather than holding a
        # Python wrapper around a since-deleted C++ object.
        self.project.layersWillBeRemoved.connect(self._on_layers_removed)
        # Clearing the project (closing it, or reading another in) takes the
        # site's group with it. A group read back from a saved project still
        # carries the token, but it is the file's snapshot, not the live
        # group: the next `ensure_tables` takes it over instead (#78, see
        # `_take_over_restored_copies`), and with a site open that happens
        # as soon as the read has returned (#326), so the file's stale
        # copies never linger.
        self.project.cleared.connect(self._forget_group)
        self.project.readProject.connect(self._on_project_read)
        # Registered here, in the constructor, for the same reason the
        # session signals above are: this must be in place before the
        # first site_opened could fire, not whenever someone remembers.
        session.picks.set_pick_store(self)

    # ---- lifecycle --------------------------------------------------------
    def _on_site_opened(self) -> None:
        self.detach()
        self._detached = False
        site = self.session.site
        self._unfiled = dict(site.relocated_keys) if site is not None else {}
        self._report_follow = True
        try:
            self.refresh()
        finally:
            self._report_follow = False

    def _forget_group(self) -> None:
        self._group = None

    def _on_project_read(self, *_args: Any) -> None:
        """#78: a QGIS project read with a site open. Its copies of the
        site's tables are taken over straight after, not on the next site
        change.

        #326: not inside the read itself, which is still running when it
        emits `readProject`. QGIS leaves a layer removed then in the
        project's snapping config, pointing at the deleted layer, and the
        next project save crashed QGIS on it. Once `read()` has returned, a
        removal takes the layer out of the snapping config as usual."""
        if self.session.site is None or self._detached:
            return
        QTimer.singleShot(0, self._take_over_after_read)

    def _take_over_after_read(self) -> None:
        # The site may have closed, or the plugin unloaded, since the read.
        if self.session.site is None or self._detached:
            return
        # Swapping the file's copies for the same tables changes nothing the
        # user would save: a project that was unmodified stays so, as it did
        # when the read's own end marked it clean after the takeover.
        clean = not self.project.isDirty()
        try:
            self.refresh()
        except Exception as exc:  # noqa: BLE001 -- a timer slot must never raise
            _log(f"could not refresh the site's tables after reading the project: {exc}")
        self.tables_reopened.emit()
        if clean:
            self.project.setDirty(False)
            # QGIS desktop moves its map canvas onto the new layers on a
            # queued call, and marks the project modified as it does: clean
            # it again once that has run (measured on 3.44.7). If QGIS ever
            # does it later still, the project shows as modified, nothing worse.
            QTimer.singleShot(0, self._still_unmodified)

    def _still_unmodified(self) -> None:
        if not self._detached:
            self.project.setDirty(False)

    def _on_layers_removed(self, ids: list[str]) -> None:
        gone = {
            name for name, lyr in self.layers.items() if not sip.isdeleted(lyr) and lyr.id() in ids
        }
        for name in gone:
            del self.layers[name]

    def detach(self) -> None:
        # Finding A hazard 2: unbind BEFORE `_commit_pending_edits()` can
        # fire a commit, not merely guard `_on_picks_edited` against one.
        #
        # An earlier version of this comment justified that by what
        # `SiteSession.close_site` happens to do before emitting
        # `site_closed` (clear session state first). Checked against all
        # three callers of `detach()`, that justification is false on two
        # of them:
        #   - `close_site()` -> `site_closed`: session state IS already
        #     cleared here, as that reasoning assumed.
        #   - `_on_site_opened` (bound to `site_opened`): `detach()` runs
        #     with the session already holding the NEW site, not none.
        #   - `plugin.unload()`: calls `layers.detach()` directly.
        #     `close_site()` is never called, so the session still holds
        #     the OLD site -- and the docks have been `deleteLater()`'d
        #     but not yet destroyed. This is the most dangerous of the
        #     three moments in this file, and the old reasoning had
        #     nothing to say about it.
        #
        # The reason that actually holds in all three: `detach()` IS the
        # teardown of this layer set itself, so there is never a profile
        # that should still be reading these layers -- regardless of
        # what the session holds at the time. Unbinding first is safe
        # because of what `detach()` *is*, not because of what
        # `close_site()` happens to do first.
        #
        # Verified by probe: the buffered edit is still committed to the
        # GeoPackage on every path (`_commit_pending_edits()` still runs
        # right below) -- only the notification is suppressed, and on
        # every one of the three paths above the profile is being
        # cleared, destroyed, or rebuilt for a different site anyway.
        # Nothing is hidden.
        #
        # Guarding the slot instead (checking `session.site is not None`
        # inside `_on_picks_edited`) was considered and rejected: it
        # would duplicate this same reasoning a second place, and still
        # cost a pointless emit+refresh cycle during ordinary teardown for
        # no benefit -- unbinding is both cheaper and the more direct fix
        # for a hazard that is specifically about teardown ordering.
        with contextlib.suppress(Exception):
            # In production this cannot raise (`_bound_picks` is only
            # ever `None` or a real `QgsVectorLayer`, and the two
            # realistic exceptions inside `_unbind_picks_signals` are
            # already suppressed there) -- but losing buffered picks (see
            # `_commit_pending_edits`'s own docstring: "twenty depth
            # picks over an hour, silently gone") is worse than leaking a
            # signal connection during teardown, so nothing this call
            # could possibly raise may be allowed to skip the commit
            # right after it.
            self._unbind_picks_signals()
        self._drop_overlays()
        if self.layers:
            self._commit_pending_edits()
            ids = [lyr.id() for lyr in self.layers.values() if not sip.isdeleted(lyr)]
            if ids:
                self.project.removeMapLayers(ids)
            self.layers.clear()
        self._features = None
        self._features_problem = ""
        self._unfiled = {}
        group = self.group
        if group is not None:
            parent = group.parent()
            if parent is not None:
                parent.removeChildNode(group)
        self._group = None
        self._detached = True

    def _commit_pending_edits(self) -> None:
        """Save anything still sitting in a layer's edit buffer.

        Final review, I6: `detach()` removed every layer unconditionally,
        and it runs on `site_closed` -- i.e. on every "Open site..." and
        on `unload()`. `picks` is deliberately writable (see
        `ensure_tables`: `setReadOnly(name in DERIVED)`), so a user can
        toggle editing on it in QGIS today. Verified: a layer with
        `isEditable()` and `isModified()` true and one buffered feature
        was destroyed by `removeMapLayers` with no prompt, no signal and
        no exception -- QGIS's own unsaved-edits prompt lives in the
        application's layer-removal *action*, not in
        `QgsProject::removeMapLayers`. Toggle editing, digitise twenty
        depth picks over an hour, forget "Save Layer Edits", click "Open
        site...": silently gone.

        Commit rather than refuse-and-report, which the review allowed
        instead. Refusing would mean keeping a layer bound to a package
        the session no longer owns, in a legend group `detach()` has
        already removed, while the next site opens on top of it -- a
        silent inconsistency traded for a silent loss. And there is no
        prompt to offer: this is a signal slot with no user in it, and by
        the time it runs the decision to close has been taken (the survey
        JSON's own save prompt happens before it, in `new_site`/
        `open_site`/`unload`). Committing is also the recoverable
        direction: a pick the user did not want is still visible and
        deletable, whereas a discarded one is gone.

        Every held layer, not just `picks`, so a future writable table
        gets this for free. The derived tables are `setReadOnly(True)`, so
        in practice they can never be in this state.

        If the commit fails there is nothing further to do -- the site is
        closing either way, the same "QGIS cannot be told no here"
        `unload()`'s prompt already reasons from -- so the one thing that
        must not happen is silence: it reports at `Critical`, naming the
        layer and how many edits are being lost.

        One prompt, two stores, and they do not agree -- deliberately.
        "Save the site before continuing?" (`SiteFiles.save_with_prompt`) is
        about the survey JSON. Answering **Discard** to it still gets
        buffered pick edits committed here, because `site_closed` fires
        either way and this runs on it. That reads as a contradiction and
        is not one: the prompt's Discard means "do not write my grid and
        line changes to survey.nsgeo.json", not "throw away the layer I
        was editing", and the two stores fail in opposite directions --
        an unwanted pick is visible and deletable, a discarded one is
        gone. Giving `detach()` a prompt of its own is not available
        either: it is a signal slot with no user in it, reached after the
        decision to close has been taken. What was missing was that
        nothing said so, which is why the success message above spells
        out that the site's save prompt does not cover layer edits.
        """
        for name, layer in self.layers.items():
            try:
                if sip.isdeleted(layer) or not (layer.isEditable() and layer.isModified()):
                    continue
                pending = self._pending_edit_count(layer)
                if layer.commitChanges():
                    _log(
                        f"saved {pending} unsaved edit(s) to {name!r} while closing the "
                        "site; layer edits live in the GeoPackage, not the survey file, "
                        "so the site's own save prompt does not cover them",
                        Qgis.MessageLevel.Info,
                    )
                else:
                    errors = "; ".join(layer.commitErrors()) or "no reason given"
                    _log(
                        f"could not save {pending} unsaved edit(s) to {name!r} "
                        f"before closing the site; they will be lost: {errors}",
                        Qgis.MessageLevel.Critical,
                    )
            except Exception as exc:  # noqa: BLE001 -- see rule 4 above
                # detach() is itself a signal slot (site_closed), so an
                # escape here would be swallowed and the site would half
                # close. One layer's commit failing must not stop the
                # others being tried, nor the teardown below.
                _log(
                    f"could not save unsaved edit(s) to {name!r} before closing "
                    f"the site; they will be lost: {exc}",
                    Qgis.MessageLevel.Critical,
                )

    @staticmethod
    def _pending_edit_count(layer: QgsVectorLayer) -> int:
        """How many buffered edits are about to be committed (or lost).

        Only ever used in a message, so it must not be the thing that
        raises: a provider with no edit buffer reports 0 rather than
        breaking the report it exists to fill in.

        It counts the edit buffer before the commit, not what the commit
        wrote. That is the same number only because `commitChanges()`
        returning True means every buffered edit landed; if a path that
        commits part of a buffer is ever added, its "saved N" message
        needs its own count (#25).
        """
        buf = layer.editBuffer()
        if buf is None:
            return 0
        return (
            len(buf.addedFeatures())
            + len(buf.deletedFeatureIds())
            + len(buf.changedGeometries())
            + len(buf.changedAttributeValues())
        )

    @property
    def group(self) -> Any:
        """The site's group in the Layers panel, or None if there is none.

        Wherever the user has dragged it (see `_GROUP_TOKEN`). None once
        the user has deleted it, so the next `ensure_tables` makes another.
        """
        if self._group is not None and sip.isdeleted(self._group):
            self._group = self._find_group(self.project.layerTreeRoot())
        return self._group

    def _find_group(self, node: Any) -> Any:
        for child in node.children():
            if not QgsLayerTree.isGroup(child):
                continue
            if child.customProperty(_GROUP_TOKEN) == self._group_token:
                return child
            found = self._find_group(child)
            if found is not None:
                return found
        return None

    def crs(self) -> QgsCoordinateReferenceSystem | None:
        crs = self.session.site_crs()
        return None if crs is None else QgsCoordinateReferenceSystem(crs)

    def refresh(self) -> None:
        site = self.session.site
        if site is None:
            return
        if (not site.grids and not site.lines) or self.crs() is None:
            self._drop_rtk_gaps()  # empties it first, so the clear below skips it
            self._clear_derived_tables()
            return
        try:
            if not self._has_gps_lines():
                self._drop_rtk_gaps()
            self.ensure_tables()
        except Exception as exc:  # noqa: BLE001 -- see rule 4 above
            # ensure_tables() already contains each table's own setup (see
            # below); this is the belt-and-braces catch for anything that
            # still escapes it (e.g. the group itself failing to create).
            # Nothing later in this method can do more than log too, but
            # not returning here matters: whichever refills below don't
            # depend on the table that just failed still get a chance.
            _log(f"could not prepare the site's tables: {exc}", Qgis.MessageLevel.Critical)
        for name, fn in (
            ("grids", self.refill_grids),
            ("lines", self.refill_lines),
            ("marks", self.refill_marks),
            ("cuts", self.refill_cuts),
            ("rtk_gaps", self.refill_rtk_gaps),
            ("trimmed", self.refill_trimmed),
            ("suggestions", self.refill_suggestions),
        ):
            try:
                fn()
            except Exception as exc:  # noqa: BLE001 -- see rule 4 above
                _log(f"could not refill {name!r}: {exc}", Qgis.MessageLevel.Critical)
        # After the refills, so a pick follows the line as it is NOW. Every
        # change to a line or grid reaches here through `lines_changed` or
        # `grids_changed`, which is why following needs no hook of its own
        # (line editing spec §4.4).
        try:
            moved = self.follow_lines()
        except Exception as exc:  # noqa: BLE001 -- see rule 4 above
            _log(f"could not move the picks onto their lines: {exc}", Qgis.MessageLevel.Critical)
            return
        if moved and self._report_follow:
            self._tell(
                f"updated {moved} pick(s) to sit on their lines and cuts, at the current velocity"
            )

    def _tell(self, message: str) -> None:
        """Hand `message` to the plugin's `on_info`, if it gave one. The one
        place this class calls out into plugin code from a method a Qt slot
        reaches, so it guards the call itself."""
        if self.on_info is None:
            return
        try:
            self.on_info(message)
        except Exception as exc:  # noqa: BLE001 -- see this method's own docstring
            _log(f"the on_info callback raised: {exc}", Qgis.MessageLevel.Critical)

    def _key_of(self, feature: QgsFeature) -> str:
        """A `picks` row's line key as the session knows it: the new key of a
        line relocated on open and not saved since (#317), else as stored."""
        stored = _as_str(_attr(feature, "line_key"))
        return self._unfiled.get(stored, stored)

    def _filed_key(self, key: str) -> str:
        """The key to file a pick on `key` under: its line's old key while the
        relocation is unsaved (#317), so the line's picks stay together."""
        for old, new in self._unfiled.items():
            if new == key:
                return old
        return key

    def _on_saved(self) -> None:
        """The survey file now records the relocated paths (#317): file the
        picks under their lines' new keys, committed rows and rows still in
        QGIS's editing buffer alike."""
        unfiled, self._unfiled = self._unfiled, {}
        layer = self._picks_layer()
        if not unfiled or layer is None:
            return
        try:
            provider = layer.dataProvider()
            index = provider.fields().indexOf("line_key")
            changes = {
                f.id(): {index: unfiled[key]}
                for f in provider.getFeatures()
                if (key := _as_str(_attr(f, "line_key"))) in unfiled
            }
            if changes and not provider.changeAttributeValues(changes):
                raise RuntimeError(provider.error().message())
            buffer = layer.editBuffer()
            if buffer is not None:
                layer_index = layer.fields().indexOf("line_key")
                for fid, feature in buffer.addedFeatures().items():
                    key = _as_str(_attr(feature, "line_key"))
                    if key in unfiled:
                        layer.changeAttributeValue(fid, layer_index, unfiled[key])
            layer.triggerRepaint()
        except Exception as exc:  # noqa: BLE001 -- a slot on `saved` must never raise
            _log(
                f"could not file the picks under their lines' new paths: {exc}",
                Qgis.MessageLevel.Critical,
            )

    def follow_lines(self) -> int:
        """Put every authored pick back on its line: map position, distance,
        depth and velocity re-derived from the line's current placement and
        resolved velocity. Returns the number of rows written
        (line editing spec §4.4).

        A pick is a trace and a time on a line; everything else about it is
        a convenience, so a line that moves, or whose velocity changes,
        takes its picks with it. `trace`, `time_ns`, `zero_ns`, `stack_json`,
        `note`, `created`, `feature_id` and `seq` are never touched: `time_ns`
        is measured from the row's own `zero_ns`, and `follow_zero` is the
        only writer of the time.

        `picks` cannot be regenerated, so this writes through the loaded
        layer's data provider -- committed rows only -- and never reads or
        changes the edit buffer: a note typed in editing mode survives
        (the buffer commits field by field), and a row added in editing mode
        follows once it is saved. Only the rows whose values differ are
        written, so a refresh that changes nothing writes nothing.

        A row on a cut follows the same way (`_follow_cut_pick`): placed from
        its `distance_m` on the cut, never at its column.

        Left exactly as they are: a row whose `line_key` is no site line (a
        removed line's picks wait for it to come back) and a row with no trace
        or time (digitised by hand). A row on a line with no grid or no
        distance axis keeps its geometry and `distance_m`, but its depth and
        velocity still follow the line's velocity: the user's decision 7 says
        whenever a line's resolved velocity changes, its picks' depth and
        velocity are worked out again from their time, and that outranks
        §4.4's "untouched", which was about position (line editing spec §3
        decision 7). A trace past the end of its line sits on the last trace
        with no distance, as `_pick_point` places it.
        """
        layer = self._picks_layer()
        site = self.session.site
        if layer is None or site is None:
            return 0
        target = self.crs()
        if target is not None and layer.crs() != target:
            # `write_pick`'s guard, for the same reason: positions computed
            # into the package CRS must not land in a layer declaring another.
            _log(
                f"picks were not moved onto their lines: the layer's CRS "
                f"({layer.crs().authid()}) does not match the package CRS ({target.authid()})",
                Qgis.MessageLevel.Critical,
            )
            return 0
        provider = layer.dataProvider()
        keys = set(self.session.keys())
        cut_keys = set(self.session.cut_keys())
        # One computation per line, however many picks it carries. None
        # marks a line with no points to put a pick on (no grid and no GPS
        # track, or no distance axis): its picks still follow its velocity.
        placed: dict[str, list[QgsPointXY] | None] = {}
        failed: set[str] = set()
        geometry_changes: dict[int, QgsGeometry] = {}
        attribute_changes: dict[int, dict[int, Any]] = {}
        for feature in provider.getFeatures():
            key = self._key_of(feature)
            trace, time_ns = _attr(feature, "trace"), _attr(feature, "time_ns")
            if is_cut_key(key):
                derived_cut = self._cut_pick_derivation(feature, key, cut_keys, failed)
                if derived_cut is not None:
                    point, depth, velocity = derived_cut
                    _stage_point(feature, point, geometry_changes)
                    _stage_fields(
                        feature,
                        provider,
                        [("depth_m", depth), ("velocity_m_ns", velocity)],
                        attribute_changes,
                    )
                continue
            if key not in keys or trace == NULL or time_ns == NULL:
                continue
            if key not in placed:
                line = self.session.line_for_key(key)
                placed[key] = self._line_points(line, site.frames)
            coords = placed[key]
            if key in failed:
                continue
            try:
                distance, depth, velocity = self.session.picks.derived_pick_fields(
                    key, int(trace), float(time_ns)
                )
            except Exception as exc:  # noqa: BLE001 -- one bad line must not stop the rest
                _log(f"could not re-derive the picks on {key}: {exc}", Qgis.MessageLevel.Critical)
                failed.add(key)
                continue
            derived = [("depth_m", depth), ("velocity_m_ns", velocity)]
            if coords is not None:
                _stage_point(feature, _clamped(coords, int(trace)), geometry_changes)
                derived.insert(0, ("distance_m", distance))
            _stage_fields(feature, provider, derived, attribute_changes)
        if geometry_changes and not provider.changeGeometryValues(geometry_changes):
            raise RuntimeError(
                f"could not move the picks onto their lines: {provider.error().message()}"
            )
        if attribute_changes and not provider.changeAttributeValues(attribute_changes):
            raise RuntimeError(
                f"could not update the picks' depth and velocity: {provider.error().message()}"
            )
        written = len(geometry_changes.keys() | attribute_changes.keys())
        if written:
            layer.triggerRepaint()
        return written

    def _cut_pick_derivation(
        self, feature: QgsFeature, key: str, cut_keys: set[str], failed: set[str]
    ) -> tuple[QgsPointXY, float | None, float | None] | None:
        """What `follow_lines` stages for one row on a cut (cut spec §4.8,
        calls 3, 12, 16): `(point, depth, velocity)`, or None to leave the
        row alone.

        Position comes from the stored `distance_m`, which is never
        rewritten: a grid that moves takes the cut, and so the pick, with
        it, and a pick past a shrunk grid's edge keeps its distance. Depth
        and velocity come from the cut's velocity. A row whose cut is gone
        (deleted, never saved, or on a removed grid) or whose distance or
        time is NULL is left exactly as it is: the pick stays where it was
        last written. Staging is `follow_lines`', shared with line picks.
        """
        distance, time_ns = _attr(feature, "distance_m"), _attr(feature, "time_ns")
        if key not in cut_keys or key in failed or distance == NULL or time_ns == NULL:
            return None
        try:
            depth, velocity = self.session.picks.derived_cut_pick_fields(
                key, float(distance), float(time_ns)
            )
            point = self._cut_point(self.session.cut_for_key(key), float(distance))
        except Exception as exc:  # noqa: BLE001 -- one bad cut must not stop the rest
            _log(f"could not re-derive the picks on {key}: {exc}", Qgis.MessageLevel.Critical)
            failed.add(key)
            return None
        assert point is not None  # the distance is not NULL
        return point, depth, velocity

    def _on_stack_changed(self, key: str) -> None:
        """A stack change on any line, previewed or not (a stack change is
        never a hover): move that line's picks onto its zero, reading the
        line from disk if no samples are attached. Does nothing when the key
        has no pick rows or its zero cannot be found."""
        self._follow_key(key, load=True)

    def _on_line_opened(self, key: str) -> None:
        """A line became the working line: if it is the current line, move
        its picks onto its zero when that is known without reading (samples
        already cached by a hover). When it is not yet known, `line_loaded`
        follows once the load lands."""
        if key and key == self.session.current_key:
            self._follow_key(key, load=False)

    def _on_line_loaded(self, key: str) -> None:
        """Samples arrived for `key`: follow only when it is the working
        line. A preview-only or stale hover load never writes `picks`."""
        if key and key == self.session.current_key:
            self._follow_key(key, load=False)

    def _follow_key(self, key: str, *, load: bool) -> None:
        """Shared body of the three slots above; guarded, never raises.

        A cut is never followed: its picks are on its cube's clock, which no
        line's zero moves (cut spec call 18).
        """
        if is_cut_key(key):
            return
        try:
            layer = self._picks_layer()
            if layer is None or not any(
                self._key_of(f) == key for f in layer.dataProvider().getFeatures()
            ):
                return
            zero = self.session.line_zero(key, load=load)
            if zero is None:
                return
            self.follow_zero(key, zero)
        except Exception as exc:  # noqa: BLE001 -- a Qt slot must not raise
            _log(
                f"could not move the picks on {key} to its time zero: {exc}",
                Qgis.MessageLevel.Critical,
            )

    def follow_zero(self, key: str, zero_ns: float) -> int:
        """Re-measure the picks of line `key` from `zero_ns`: each row whose
        stored zero (NULL counts as 0.0) differs gets `time_ns` retimed so it
        keeps its radar time, `zero_ns` set, and `depth_m` / `velocity_m_ns`
        derived again from the new time. Returns the number of rows written
        (#97).

        Written through the data provider only, committed rows, never the
        edit buffer, as `follow_lines` does. Rows with no trace or time are
        left alone.
        """
        layer = self._picks_layer()
        if layer is None or self.session.site is None:
            return 0
        provider = layer.dataProvider()
        # A time or zero waiting in the edit buffer was typed against the
        # old zero; it must not be re-read against the new one. Read only.
        pending: set[int] = set()
        buffer = layer.editBuffer()
        if buffer is not None:
            names = ("time_ns", "zero_ns")
            for fid, edits in buffer.changedAttributeValues().items():
                if any(layer.fields().at(i).name() in names for i in edits):
                    pending.add(fid)
        changes: dict[int, dict[int, Any]] = {}
        for feature in provider.getFeatures():
            if self._key_of(feature) != key or feature.id() in pending:
                continue
            trace, time_ns = _attr(feature, "trace"), _attr(feature, "time_ns")
            if trace == NULL or time_ns == NULL:
                continue
            stored = _as_float(_attr(feature, "zero_ns")) or 0.0
            if abs(stored - zero_ns) <= _SAME:
                continue
            new_time = float(retime_ns(float(time_ns), stored, zero_ns))
            _, depth, velocity = self.session.picks.derived_pick_fields(key, int(trace), new_time)
            changes[feature.id()] = {
                provider.fieldNameIndex("time_ns"): new_time,
                provider.fieldNameIndex("zero_ns"): float(zero_ns),
                provider.fieldNameIndex("depth_m"): depth,
                provider.fieldNameIndex("velocity_m_ns"): velocity,
            }
        if changes and not provider.changeAttributeValues(changes):
            raise RuntimeError(
                f"could not move the picks to the line's time zero: {provider.error().message()}"
            )
        if changes:
            layer.triggerRepaint()
            self.session.picks_changed.emit()
        return len(changes)

    def _has_gps_lines(self) -> bool:
        site = self.session.site
        return site is not None and any(
            isinstance(line.placement, TrackPlacement) for line in site.lines
        )

    def _drop_rtk_gaps(self) -> None:
        """`rtk_gaps` belongs to a site with GPS lines (walkthrough G9): when the
        last one is gone, empty the table so a later reader of the file sees no
        stale gaps, then take the layer out of the group and the project. The
        table itself stays in the GeoPackage."""
        layer = self.layers.get("rtk_gaps")
        if layer is None:
            return
        if not sip.isdeleted(layer):
            try:
                self._refill("rtk_gaps", [])
            except Exception as exc:  # noqa: BLE001 -- see rule 4 above
                _log(f"could not clear 'rtk_gaps': {exc}", Qgis.MessageLevel.Critical)
        self._drop_loaded_layer("rtk_gaps")

    def _clear_derived_tables(self) -> None:
        """The site has no grid and no line (or no CRS), so there is nothing
        to derive geometry from. The tables were already created while a grid
        or line existed, so clear them rather than leaving the last
        features on the map. `picks` is untouched, same as every other refill."""
        for name in DERIVED:
            if name not in self.layers:
                continue  # a site that has never had a grid: nothing to clear
            try:
                self._refill(name, [])
            except Exception as exc:  # noqa: BLE001 -- see rule 4 above
                _log(f"could not clear {name!r}: {exc}", Qgis.MessageLevel.Critical)

    # ---- tables -----------------------------------------------------------
    def ensure_tables(self) -> None:
        path = str(self.session.gpkg_path)
        crs = self.crs()
        assert crs is not None
        gps = self._has_gps_lines()
        if self.group is None:
            # Before any table is prepared, so a picks rebuild never runs
            # under a restored copy still holding the table open.
            self._take_over_restored_copies(path)
        for name, (wkb, spec) in TABLES.items():
            if name == "rtk_gaps" and not gps:
                continue  # only a site with GPS lines carries it
            try:
                self._ensure_table(path, name, wkb, spec, crs)
            except Exception as exc:  # noqa: BLE001 -- see rule 4 above
                # This is the largest failure surface in the module (a
                # schema probe, for `picks` a full migration, a create):
                # one table's setup failing here must not silently cancel
                # trying the other three, the same containment refresh()
                # already gives each refill.
                _log(f"could not prepare table {name!r}: {exc}", Qgis.MessageLevel.Critical)
        try:
            self._ensure_features_table(path)
            self._features_problem = ""
        except Exception as exc:  # noqa: BLE001 -- see rule 4 above
            self._features_problem = str(exc)
            _log(f"could not prepare table {FEATURES!r}: {exc}", Qgis.MessageLevel.Critical)
        group = self.group
        if group is None:
            # #68: on top, above any imagery already open, rather than
            # appended under it. Only here, where the group is made: one the
            # user has since moved stays where they put it.
            group = self.project.layerTreeRoot().insertGroup(0, f"nsgeo · {self.session.site_name}")
            self._group_token = uuid.uuid4().hex
            group.setCustomProperty(_GROUP_TOKEN, self._group_token)
            self._group = group
        opened = []
        for name in LEGEND_ORDER:
            if name in self.layers or (name == "rtk_gaps" and not gps):
                continue
            try:
                layer = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
                if not layer.isValid():
                    raise RuntimeError(f"could not open table {name!r} in {path}")
                layer.setReadOnly(name in DERIVED)
                self.project.addMapLayer(layer, False)
                group.insertLayer(self._legend_row(group, name), layer)
                self.layers[name] = layer
                opened.append(layer)
            except Exception as exc:  # noqa: BLE001 -- see rule 4 above
                _log(f"could not open table {name!r}: {exc}", Qgis.MessageLevel.Critical)
        # A just-(re)created table's provider feature count is sometimes
        # left at the GPKG driver's -1 "not yet counted" sentinel until
        # something forces a recount -- measured to need every table in
        # this GeoPackage opened first: reloading a layer immediately
        # after opening it does not reliably clear it, reloading again
        # once the whole batch is open does. feature_count() below also
        # falls back to counting directly, belt and braces.
        for layer in opened:
            layer.reload()
        # Finding A: (re)bind regardless of whether "picks" is among
        # `opened` this call -- an ordinary refresh with nothing to open
        # reaches here too, and `_bind_picks_signals` is a no-op in effect
        # when the bound object hasn't changed (unbind-then-rebind onto
        # the same layer nets one connection, same as before).
        self._bind_picks_signals()

    def _take_over_restored_copies(self, path: str) -> None:
        """#78: a QGIS project saved with the site open brings back the
        site's group and its tables. Those copies are never refreshed or
        styled, and opening the site beside them made a second group.

        Every layer in the Layers panel showing one of this site's `TABLES`
        that is not one of ours is dropped, wherever it sits. The group
        holding the first of them, in tree order, becomes the site's group:
        it keeps its name and place and gets a fresh `_GROUP_TOKEN`, and the
        live tables open into it above anything else the user keeps there
        (exported GeoTIFFs, their own layers), which is left alone.

        A copy with unsaved edits is the same GeoPackage table, so its edits
        are real: committed first, as `detach` does. One whose commit fails
        stays where it is, reported at Critical, rather than being removed
        with its edit buffer (`removeMapLayers` drops it without a word).
        Its group is then not taken over: `detach` removes the site's group,
        and the project drops a removed group's layers, edits and all.
        """
        package = Path(path).resolve()
        live = {lyr.id() for lyr in self.layers.values() if not sip.isdeleted(lyr)}
        copies = []
        for node in self.project.layerTreeRoot().findLayers():  # tree order, any depth
            layer = node.layer()
            if layer is None or layer.id() in live:
                continue
            name = self._site_table_name(layer, package)
            if name is not None:
                parent = node.parent()
                # The root is no group to take over. Compared by its having no
                # parent, not by identity: the root's wrapper as a parent is a
                # QgsLayerTreeGroup, not the QgsLayerTree `layerTreeRoot` gives.
                group = parent if parent.parent() is not None else None
                copies.append((name, layer, group))
        kept = set()
        for name, layer, group in copies:
            try:
                dropped = self._drop_restored_copy(name, layer)
            except Exception as exc:  # noqa: BLE001 -- see rule 4 above
                dropped = False
                _log(
                    f"could not remove the copy of {name!r} the QGIS project brought back: {exc}",
                    Qgis.MessageLevel.Critical,
                )
            if not dropped and group is not None:
                kept.add(sip.unwrapinstance(group))
        taken = next(
            (
                group
                for _, _, group in copies
                if group is not None
                and not sip.isdeleted(group)
                and sip.unwrapinstance(group) not in kept
            ),
            None,
        )
        if taken is not None:
            self._group_token = uuid.uuid4().hex
            taken.setCustomProperty(_GROUP_TOKEN, self._group_token)
            self._group = taken

    @staticmethod
    def _site_table_name(layer: QgsMapLayer, package: Path) -> str | None:
        """The `TABLES` name `layer` shows from `package`, else None."""
        if layer.providerType() != "ogr":
            return None
        parts = QgsProviderRegistry.instance().decodeUri("ogr", layer.source())
        name = parts.get("layerName")
        where = parts.get("path")
        if name not in TABLES or not where or Path(where).resolve() != package:
            return None
        return name

    def _drop_restored_copy(self, name: str, layer: QgsMapLayer) -> bool:
        """Remove one restored copy: True if it is gone, False if kept."""
        if isinstance(layer, QgsVectorLayer) and layer.isEditable() and layer.isModified():
            pending = self._pending_edit_count(layer)
            if not layer.commitChanges():
                errors = "; ".join(layer.commitErrors()) or "no reason given"
                _log(
                    f"a copy of {name!r} brought back by the QGIS project has {pending} "
                    f"unsaved edit(s) that could not be saved ({errors}); it is left in "
                    "the Layers panel beside the site's own table so they are not lost",
                    Qgis.MessageLevel.Critical,
                )
                return False
            _log(
                f"saved {pending} unsaved edit(s) to the copy of {name!r} brought back by "
                "the QGIS project, before replacing it with the site's own",
                Qgis.MessageLevel.Info,
            )
        self.project.removeMapLayer(layer.id())
        return True

    def _ensure_features_table(self, path: str) -> None:
        """Create `features` only when it is absent, add any field an older
        table lacks, and hold it open (not in the project). Never rebuilt, never
        dropped: a table present but unopenable is refused, not replaced."""
        if self._features_layer() is not None:
            return
        crs, _ = self._table_schema(path, FEATURES)
        if crs is _TABLE_UNREADABLE:
            raise RuntimeError(
                f"the features table in {path} is present but could not be opened; "
                "refusing to replace it -- it has no other source of truth"
            )
        if crs is None:
            self._create_table(path, FEATURES, QgsWkbTypes.Type.NoGeometry, FEATURES_SPEC, None)
        layer = QgsVectorLayer(f"{path}|layername={FEATURES}", FEATURES, "ogr")
        if not layer.isValid():
            raise RuntimeError(f"could not open table {FEATURES!r} in {path}")
        missing = [(n, k) for n, k in FEATURES_SPEC if layer.fields().indexOf(n) < 0]
        if missing:
            provider = layer.dataProvider()
            if not provider.addAttributes([QgsField(n, _KIND[k]) for n, k in missing]):
                raise RuntimeError(
                    f"could not add fields to {FEATURES!r}: {_provider_reason(provider)}"
                )
            layer.updateFields()
        self._features = layer

    def _legend_row(self, group: Any, name: str) -> int:
        """Where table `name` goes in `group`: just below the lowest of the
        tables above it in LEGEND_ORDER that are already there, else on
        top. A new group so fills in LEGEND_ORDER, and a table reopened after
        the user removed it goes back to its place, not under the slice
        preview, without undoing any rearranging the user has done."""
        above = {
            self.layers[n].id()
            for n in LEGEND_ORDER[: LEGEND_ORDER.index(name)]
            if n in self.layers and not sip.isdeleted(self.layers[n])
        }
        row = 0
        for i, child in enumerate(group.children()):
            if QgsLayerTree.isLayer(child) and child.layerId() in above:
                row = i + 1
        return row

    def _ensure_table(
        self,
        path: str,
        name: str,
        wkb: Any,
        spec: list[tuple[str, str]],
        crs: QgsCoordinateReferenceSystem,
    ) -> None:
        """Create the table if it doesn't exist yet, or rebuild it if its
        on-disk CRS or field set no longer matches `crs`/`spec`. A grid's
        CRS can change after its table was first created (`replace_grid`),
        and an older package can predate a field this version of `TABLES`
        expects -- either way, refilling into a stale table would write
        the wrong CRS or crash on a missing field.

        `picks` has no other source of truth, so its rebuild
        (`_rebuild_picks`) never destroys the original until a verified
        copy exists elsewhere. The derived tables are about to be fully
        refilled by the derived refills right after this returns, so
        a plain overwrite is safe for them.

        Final review, Important 1b: `_table_schema` can now come back
        with `_TABLE_UNREADABLE` in place of a CRS -- present in the
        GeoPackage, but `QgsVectorLayer` would not open it. For `picks`
        that is refused outright rather than falling through to the
        overwrite below: `picks` has no other source of truth, so a
        table this method cannot even read must be investigated, not
        replaced. The derived tables are fully regenerable, so for them
        "broken" is still treated exactly like "absent" -- overwriting is
        the correct recovery, the same as it always was.
        """
        existing_crs, existing_fields = self._table_schema(path, name)
        if name == "picks" and existing_crs is None and self._recover_picks_backup(path):
            # `picks` is missing but a rebuild's backup is sitting on
            # disk: a previous rebuild died between renaming the
            # original out of the way and renaming the migrated table
            # into place (see _rebuild_picks). Recovered rows may or may
            # not still need the rebuild that was interrupted -- re-probe
            # rather than assume, and let the normal logic below decide.
            existing_crs, existing_fields = self._table_schema(path, name)
        if name == "picks" and existing_crs is _TABLE_UNREADABLE:
            raise RuntimeError(
                f"the picks table in {path} is present but could not be opened; "
                "refusing to overwrite it -- picks has no other source of truth, "
                "so a broken open must be investigated, not replaced"
            )
        if existing_crs is _TABLE_UNREADABLE:
            existing_crs = None  # any other table: regenerable, recover by overwriting
        up_to_date = existing_crs is not None and existing_crs == crs
        if up_to_date and existing_fields == [f for f, _ in spec]:
            return  # up to date; nothing to rebuild
        if name == "picks" and existing_crs is not None:
            self._rebuild_picks(path, wkb, spec, crs, existing_crs)
            return
        self._drop_loaded_layer(name)
        self._create_table(path, name, wkb, spec, crs)
        if name == "picks":
            # Finding B: reached only when `existing_crs` was `None`
            # above -- i.e. `picks` never existed in this package at
            # all. A table WITH rows already in it goes through
            # `_rebuild_picks` instead (the branch just above), which
            # keeps the table's own saved style through the migration and
            # styles it only when it had none -- see that method's own
            # comment for why a migrated package is styled too rather
            # than left as-is.
            self._style_new_picks_table(path)

    def _recover_picks_backup(self, path: str) -> bool:
        """True if a leftover `_PICKS_BACKUP` was renamed back into
        `picks`, False if there was nothing to recover.

        `_rebuild_picks` renames `picks` out of the way before renaming
        the verified migration into place; if the process dies in
        between, the authored rows are still on disk but under the
        backup's name -- invisible to `_table_schema` and therefore, left
        unchecked, silently replaced by a fresh empty table the next time
        `_ensure_table` runs. Restoring first means the rows are seen
        again (and, if the CRS/schema mismatch that started the
        interrupted rebuild is still there, `_rebuild_picks` runs again
        from a fully consistent starting point rather than from nothing).

        `is None` here means exactly "nothing named `_PICKS_BACKUP` is
        there" -- `_table_schema` can also come back with
        `_TABLE_UNREADABLE` (present but unopenable), which is not
        `None` and so still attempts the rename below rather than
        skipping it: a backup that is merely hard to open right now is
        still worth trying to restore, and the rename itself fails
        loudly on its own account if that turns out to be impossible.
        """
        if self._table_schema(path, _PICKS_BACKUP)[0] is None:
            return False
        _log(
            "found a leftover picks backup from an interrupted rebuild; "
            "restoring it before continuing",
            Qgis.MessageLevel.Warning,
        )
        conn = QgsProviderRegistry.instance().providerMetadata("ogr").createConnection(path, {})
        conn.renameVectorTable("", _PICKS_BACKUP, "picks")
        return True

    @staticmethod
    def _table_schema(path: str, name: str) -> tuple[Any, list[str]]:
        """The on-disk table's CRS and field names.

        Three distinguishable results in the first element:
        - `None`: no table named `name` exists in the GeoPackage at all
          (or the file itself doesn't exist yet). Safe for `_ensure_table`
          to create over.
        - a real `QgsCoordinateReferenceSystem`: the table opened fine.
        - `_TABLE_UNREADABLE`: a table named `name` IS present in the
          GeoPackage -- confirmed independently of `QgsVectorLayer`, via
          the OGR connection's own `tableExists`, which is a plain
          catalogue lookup rather than an attempt to open the layer -- but
          `QgsVectorLayer` could not open it.

        Final review, Important 1b: the first and third used to collapse
        onto the same `(None, [])`, so `_ensure_table` could not tell "no
        table yet" from "the table is broken" and treated a
        present-but-unopenable `picks` table exactly like an absent one,
        routing it into `CreateOrOverwriteLayer` and silently destroying
        it. `_ensure_table` now refuses instead, for `picks` specifically
        -- the derived tables stay recovered by overwrite either way,
        since they are fully regenerable from survey.nsgeo.json.

        Any failure probing `tableExists` itself (a connection the OGR
        provider cannot even open) is treated as `_TABLE_UNREADABLE`
        rather than `None`: guessing "broken" costs one extra Critical
        log for a table that turns out to be genuinely absent; guessing
        "absent" costs the one table with no other source of truth.
        """
        if not Path(path).exists():
            return None, []
        layer = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
        if layer.isValid():
            return layer.crs(), [f.name() for f in layer.fields() if f.name() != "fid"]
        try:
            conn = QgsProviderRegistry.instance().providerMetadata("ogr").createConnection(path, {})
            present = conn is not None and conn.tableExists("", name)
        except Exception:  # noqa: BLE001 -- see the docstring: fail toward "unreadable"
            present = True
        return (_TABLE_UNREADABLE, []) if present else (None, [])

    @staticmethod
    def _drop_table_if_exists(conn: Any, name: str) -> None:
        """Best-effort: drop `name` if the connection can see it, do
        nothing if it can't. Used only to clear a table this method is
        about to need for itself (a stale rebuild backup) -- if nothing
        is actually there, or this raises for some other reason, the
        very next operation that needs `name` to be free (a rename) fails
        loudly on its own account, so silence here never hides a real
        problem, only a no-op.
        """
        with contextlib.suppress(Exception):  # see the caller's comment
            conn.dropVectorTable("", name)

    def _rebuild_picks(
        self,
        path: str,
        wkb: Any,
        spec: list[tuple[str, str]],
        crs: QgsCoordinateReferenceSystem,
        existing_crs: QgsCoordinateReferenceSystem,
    ) -> None:
        """Rebuild `picks` without ever destroying the on-disk rows before
        a verified copy exists elsewhere. `picks` is the one table with
        no other source of truth: unlike grids/lines/marks it cannot be
        regenerated from survey.nsgeo.json, so a failure partway through
        must leave the original recoverable, never silently gone.

        Sequence: migrate every row into a fresh, differently-named table
        and confirm the row count matches exactly (the original `picks`
        is untouched throughout this part, beyond first saving the loaded
        layer's own buffered edits into it -- see below); only then rename the
        original out of the way, rename the migrated table into its
        place, and drop the renamed-out original. If the rename-in step
        itself fails, the original is renamed back before re-raising, so
        a failure *within this call* leaves a fully-populated `picks`
        table on disk -- the pre-rebuild one, or the migrated one, never
        neither. If the *process* dies between the two renames, there is
        no code left running to rename back -- `picks` is genuinely
        absent and the pre-rebuild rows sit under the backup name until
        `_ensure_table`'s next call finds it missing and recovers it via
        `_recover_picks_backup` before this method runs again.

        Every rename and drop here is a table operation inside the
        database, so a hot SQLite journal beside the package is replayed
        as on any open; the package file itself is never renamed or moved,
        which is what would orphan it (#23, `geopackage_file.sqlite_journals`).

        Rows are read off disk, so anything still in the loaded layer's
        edit buffer is saved first (`_save_picks_edits_before_rebuild`);
        without that a pick digitised in editing mode and not yet saved
        was never migrated, and its layer was then dropped with it (#22).
        """
        self._save_picks_edits_before_rebuild()
        old_rows = self._read_picks_rows(path, existing_crs, crs)

        self._create_table(path, _PICKS_REBUILD, wkb, spec, crs)
        temp_layer = QgsVectorLayer(f"{path}|layername={_PICKS_REBUILD}", _PICKS_REBUILD, "ogr")
        if not temp_layer.isValid():
            raise RuntimeError(
                f"could not open a temporary picks table in {path}; "
                f"the original picks table is untouched"
            )
        if old_rows:
            # Built against the temporary layer's own `.fields()`, not
            # `_fields(spec)`: a GPKG table always carries an implicit
            # leading "fid" field that `spec` doesn't list, and attributes
            # keyed off a Fields object one short of the provider's own
            # silently land one column over (measured directly: a pick's
            # `line_key` came back as its `time_ns` value, `time_ns` as
            # NULL). Setting by field *name* against the real fields is
            # what keeps this correct regardless of column order.
            new_field_names = {f.name() for f in temp_layer.fields()}
            feats = []
            for attrs, geom in old_rows:
                f = QgsFeature(temp_layer.fields())
                for fname, value in attrs.items():
                    if fname in new_field_names:
                        f[fname] = value
                f.setGeometry(geom)
                feats.append(f)
            ok, _ = temp_layer.dataProvider().addFeatures(feats)
            if not ok:
                raise RuntimeError(
                    f"could not migrate picks into a temporary table: "
                    f"{temp_layer.dataProvider().error().message()}; "
                    f"the original picks table is untouched"
                )
        written = temp_layer.featureCount()
        if written < 0:  # the -1 sentinel; see feature_count()
            written = sum(1 for _ in temp_layer.getFeatures())
        if written != len(old_rows):
            raise RuntimeError(
                f"picks migration wrote {written} of {len(old_rows)} rows; "
                f"the original picks table is untouched"
            )
        del temp_layer  # close the write handle before the swap below

        self._drop_loaded_layer("picks")
        conn = QgsProviderRegistry.instance().providerMetadata("ogr").createConnection(path, {})
        # A backup from an earlier, already-finished rebuild has no
        # reason to still be here (the last step of this same method
        # drops it), but if one is, the rename below would fail with
        # "table already exists" on every future rebuild forever rather
        # than just this once -- clear it first. Best-effort: if nothing
        # is there, or this connection cannot see it, there is nothing to
        # clear, and a real failure surfaces normally at the rename below
        # instead of being hidden here.
        self._drop_table_if_exists(conn, _PICKS_BACKUP)
        # The dropped table's style rows stay behind under its name (#37);
        # cleared too, unless "picks" has no style of its own for them to
        # be carried over beside -- see `_clear_backup_style_rows`.
        self._clear_backup_style_rows(conn)
        conn.renameVectorTable("", "picks", _PICKS_BACKUP)
        try:
            conn.renameVectorTable("", _PICKS_REBUILD, "picks")
        except Exception:
            # Put the verified-safe original back rather than leaving
            # "picks" missing while _PICKS_REBUILD (also verified) sits
            # under a different name.
            conn.renameVectorTable("", _PICKS_BACKUP, "picks")
            raise
        # #37: `renameVectorTable` rewrites `layer_styles.f_table_name`
        # (verified against QGIS 3.44.7), so renaming the old "picks" out
        # took its style rows -- possibly a style the user saved
        # themselves -- out to the backup's name, and the table now named
        # "picks" arrived with none. Carried back before the backup is
        # dropped, since dropping a table does not remove its style rows.
        # Only when there was no default style to carry does nsgeo style
        # the table (Finding B: a migrated package is styled too, not
        # left in QGIS's random default). After both renames, by the
        # final name, for the reason just given.
        carried = self._carry_backup_style_onto_picks(conn)
        conn.dropVectorTable("", _PICKS_BACKUP)
        if not carried:
            self._style_new_picks_table(path)

    @staticmethod
    def _clear_backup_style_rows(conn: Any) -> None:
        """Best-effort: delete the `layer_styles` rows still under
        `_PICKS_BACKUP`'s name, before the old "picks" is renamed onto that
        name, so the carry after the swap moves only that table's own.

        Only while "picks" has a default style of its own. Rows under the
        backup's name are either the orphan each rebuild before #37's fix
        left behind (and every such rebuild also styled "picks", so they
        go), or a style stranded by a rebuild killed between its rename-in
        and its carry -- possibly the user's own, and "picks" then has
        none, so they are kept and carried back. Cosmetic, so a failure is
        logged and the rebuild goes on.
        """
        try:
            if _has_style_table(conn):
                conn.executeSql(
                    f"DELETE FROM layer_styles WHERE f_table_name = '{_PICKS_BACKUP}' "
                    "AND EXISTS (SELECT 1 FROM layer_styles "
                    "WHERE f_table_name = 'picks' AND useAsDefault)"
                )
        except Exception as exc:  # noqa: BLE001 -- see the docstring
            _log(f"could not clear an old picks backup's saved style: {exc}")

    @staticmethod
    def _carry_backup_style_onto_picks(conn: Any) -> bool:
        """Move `_PICKS_BACKUP`'s `layer_styles` rows onto "picks" (#37);
        True when "picks" then has a default style.

        Every row, not just the default: a style the user saved under
        another name belongs to the same table. SQL on the OGR connection
        the renames above already use, rather than reading a style off one
        layer and saving it onto another: that would need its own
        `saveStyleToDatabaseV2` detection (see `_style_picks`), would
        carry only the default, and would still leave the backup's row to
        delete. A package with no `layer_styles` table never had a style
        saved, so there is nothing to carry. Cosmetic, so a failure is
        logged and answered by nsgeo's own style, never by failing a
        rebuild whose picks are already safely in place.
        """
        try:
            if not _has_style_table(conn):
                return False
            conn.executeSql(
                f"UPDATE layer_styles SET f_table_name = 'picks' "
                f"WHERE f_table_name = '{_PICKS_BACKUP}'"
            )
        except Exception as exc:  # noqa: BLE001 -- see the docstring
            _log(f"could not keep the picks layer's saved style through its rebuild: {exc}")
            return False
        try:
            rows = conn.executeSql(
                "SELECT COUNT(*) FROM layer_styles WHERE f_table_name = 'picks' AND useAsDefault"
            )
        except Exception as exc:  # noqa: BLE001 -- see the docstring
            # The rows did move; styling now could overwrite a carried
            # "default" with nsgeo's, so leave the table as carried.
            _log(f"could not check the picks layer's carried style: {exc}")
            return True
        return bool(rows and rows[0] and rows[0][0])

    def _save_picks_edits_before_rebuild(self) -> None:
        """Commit the loaded `picks` layer's edit buffer before a rebuild
        reads the table off disk (#22).

        `_rebuild_picks` migrates what is on disk, then drops the loaded
        layer: a pick added, moved or deleted in editing mode and not yet
        saved was neither migrated nor kept, with no prompt and no log
        line -- the same loss `detach()` had before I6 (see
        `_commit_pending_edits`), on a grid's CRS change ("Edit grid...").
        Committing is the recoverable direction for the same reason given
        there: an unwanted pick stays visible and deletable, a discarded
        one is gone.

        Unlike a site close, a rebuild can be refused, so a commit that
        fails raises instead of going on without the edits: `picks` is not
        rebuilt and stays in its old CRS, whatever part of the commit did
        not land stays in the buffer (a commit applies its stages in turn,
        so an earlier stage may already be on disk), and `ensure_tables`
        reports it at Critical; the rebuild is tried again on the next
        refresh. Nothing is discarded either way.

        The layer's own signals are unbound first, as `detach()` does:
        the commit would otherwise reach `_on_picks_committed`, whose
        `follow_lines` refuses -- at Critical -- to write into a layer
        still in the old CRS. `ensure_tables` rebinds the new layer when
        it finishes, and `refresh` follows the lines after that.
        """
        layer = self._picks_layer()
        if layer is None or not (layer.isEditable() and layer.isModified()):
            return
        with contextlib.suppress(Exception):  # as in detach(): never skip the commit
            self._unbind_picks_signals()
        pending = self._pending_edit_count(layer)
        if not layer.commitChanges():
            errors = "; ".join(layer.commitErrors()) or "no reason given"
            raise RuntimeError(
                f"could not save {pending} unsaved edit(s) to 'picks' before rebuilding "
                f"it, so it was not rebuilt; what did not save is still in the layer's "
                f"edit buffer. Save or roll back the picks layer's edits, then reopen "
                f"the site: {errors}"
            )
        _log(
            f"saved {pending} unsaved edit(s) to 'picks' before rebuilding it for the "
            "site's new CRS or fields",
            Qgis.MessageLevel.Info,
        )

    def _require_transform(
        self, source: QgsCoordinateReferenceSystem, target: QgsCoordinateReferenceSystem
    ) -> QgsCoordinateTransform:
        """A validated coordinate transform, or a loud failure.

        An invalid transform (PROJ has no path between the two CRSs --
        measured with a projected CRS on Earth and a geographic one on
        Mars) does not raise: `QgsCoordinateTransform.isValid()` is
        False, `isShortCircuited()` is True, and both the point- and
        geometry-based `transform()` calls silently return their input
        unchanged while reporting success. Left unchecked, that relabels
        a pick, grid, or line into the wrong CRS while looking like a
        completed transform -- the same defect class as writing a grid's
        old CRS into its table forever (this round's Finding 1),
        discovered while fixing picks specifically but not limited to it.
        """
        transform = QgsCoordinateTransform(source, target, self.project)
        if not transform.isValid():
            raise RuntimeError(
                f"no coordinate transform from {source.authid() or source.toWkt()} to "
                f"{target.authid() or target.toWkt()}; refusing to silently relabel geometry"
            )
        return transform

    def _read_picks_rows(
        self,
        path: str,
        existing_crs: QgsCoordinateReferenceSystem,
        target_crs: QgsCoordinateReferenceSystem,
    ) -> list[tuple[dict[str, Any], QgsGeometry]]:
        """Every row of the current on-disk `picks` table as a plain
        (field name -> value, geometry) pair, geometry already transformed
        if the CRS is changing. Read out *before* the table is touched --
        authored data, unlike grids/lines/marks there is nowhere else
        this comes from, so it must not be silently discarded or
        mis-transformed. Kept as plain dicts rather than `QgsFeature`
        objects tied to the old schema, since the new table's field set
        (and its implicit `fid` column) may not match.

        Final review, Important 1a: raises rather than returning `[]`
        when the on-disk table will not open at all. This is only ever
        reached from `_rebuild_picks`, which is only ever called when
        `_ensure_table`'s own `_table_schema` probe *just* opened this
        same table successfully (`existing_crs is not None`) -- so a
        failure to open it here means something changed between the two
        opens, and that is a real problem, not an empty table. Returning
        `[]` used to make the two indistinguishable: `_rebuild_picks`'s
        safety gate compares the migrated row count against
        `len(old_rows)`, so `[]` here made that compare 0 == 0, pass
        trivially, and go on to rename the real (unread) table out to the
        backup, rename an empty table into its place, and drop the
        backup -- every pick gone, reported as a successful migration. A
        table that genuinely opens and genuinely has no rows still
        correctly returns `[]` below; only "could not open it at all" now
        raises.
        """
        old_layer = QgsVectorLayer(f"{path}|layername=picks", "picks", "ogr")
        if not old_layer.isValid():
            raise RuntimeError(
                f"could not open the existing picks table in {path} to read it before "
                "migrating it; the original picks table is untouched"
            )
        transform = None
        if existing_crs != target_crs:
            transform = self._require_transform(existing_crs, target_crs)
        field_names = [f.name() for f in old_layer.fields() if f.name() != "fid"]
        rows = []
        for old in old_layer.getFeatures():
            attrs = {fname: old[fname] for fname in field_names}
            geom = old.geometry()
            if transform is not None and not geom.isNull():
                result = geom.transform(transform)
                if result != Qgis.GeometryOperationResult.Success:
                    raise RuntimeError(
                        f"could not transform a pick's geometry from "
                        f"{existing_crs.authid()} to {target_crs.authid()} (error {result})"
                    )
            rows.append((attrs, geom))
        return rows

    def _drop_loaded_layer(self, name: str) -> None:
        """Remove the loaded layer `name` from the project.

        `removeMapLayer` discards a layer's edit buffer without a word
        (see `_commit_pending_edits`). The one caller that can reach here
        with edits worth keeping, `_rebuild_picks`, saves them first; any
        other path that still arrives with some is reported at Critical
        rather than lost in silence (#22). Not committed here: on the
        rebuild path the rows have already been read, so a commit now
        would land in the table about to be dropped.
        """
        layer = self.layers.pop(name, None)
        if layer is None or sip.isdeleted(layer):
            return
        if layer.isEditable() and layer.isModified():
            _log(
                f"removing {name!r} with {self._pending_edit_count(layer)} unsaved "
                "edit(s) still in its edit buffer; they are lost",
                Qgis.MessageLevel.Critical,
            )
        self.project.removeMapLayer(layer.id())

    def _create_table(
        self,
        path: str,
        name: str,
        wkb: Any,
        spec: list[tuple[str, str]],
        crs: QgsCoordinateReferenceSystem | None,
    ) -> None:
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = name
        opts.actionOnExistingFile = (
            QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            if Path(path).exists()
            else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
        )
        writer = QgsVectorFileWriter.create(
            path,
            _fields(spec),
            wkb,
            QgsCoordinateReferenceSystem() if crs is None else crs,
            self.project.transformContext(),
            opts,
        )
        if writer.hasError() != QgsVectorFileWriter.WriterError.NoError:
            raise RuntimeError(f"could not create table {name!r}: {writer.errorMessage()}")
        del writer  # closes the file handle before the layer opens it

    # ---- geometry helpers -------------------------------------------------
    def _transform_for(self, grid_crs: str) -> QgsCoordinateTransform | None:
        target = self.crs()
        assert target is not None
        source = QgsCoordinateReferenceSystem(grid_crs)
        if source == target:
            return None
        return self._require_transform(source, target)

    def _points(self, xy: np.ndarray, grid_crs: str) -> list[QgsPointXY]:
        tr = self._transform_for(grid_crs)
        pts = [QgsPointXY(float(x), float(y)) for x, y in np.asarray(xy, dtype=float)]
        return [tr.transform(p) for p in pts] if tr is not None else pts

    def _line_crs(self, line: Line) -> str | None:
        """The CRS `line`'s own coordinates are in: its grid's, or for a GPS
        line the CRS its track was projected into. None for a line placed
        by a grid the site no longer has."""
        # A GPS line's coordinates are in its own CRS even when it names a
        # grid (M17c), so the placement is asked first.
        if isinstance(line.placement, TrackPlacement):
            return line.placement.crs
        grid = self.session.grid_for_line(line)
        return None if grid is None else grid.crs

    def _line_points(self, line: Line, frames: dict[str, Grid]) -> list[QgsPointXY] | None:
        """World points for every trace of `line`, or None when the line
        cannot be positioned at all.

        Only `Line.trace_coords` is guarded: it (by way of
        `GridPlacement.distance_along`) raises `ValueError` for a
        time-triggered acquisition (traces_per_metre <= 0), a property of
        one file that must not abort the whole table. `self._points`
        (the CRS transform) stays outside the guard -- a `ValueError`
        from there is a real bug (a bad shape, a broken transform), not
        an unplaceable line, and must not be misreported as one.
        """
        crs = self._line_crs(line)
        if crs is None:
            return None
        try:
            xy = line.trace_coords(frames)
        except ValueError as exc:
            _log(f"{line.path.name} could not be placed and was left out of the map: {exc}")
            return None
        return self._points(xy, crs)

    @property
    def refilling_lines(self) -> int:
        """Truthy while the `lines` layer is being refilled (read-only, for MapLink)."""
        return self._refilling_lines

    def _refill(self, name: str, features: list[QgsFeature]) -> None:
        if name != "lines":
            self._refill_table(name, features)
            return
        self._refilling_lines += 1
        try:
            self._refill_table(name, features)
        finally:
            self._refilling_lines -= 1

    def _refill_table(self, name: str, features: list[QgsFeature]) -> None:
        layer = self.layers[name]
        target = self.crs()
        # A table whose own prep failed this cycle (ensure_tables()
        # contains that failure and moves on, but does not track which
        # table it was) must not be refilled anyway: the geometry being
        # written is computed in `target`, so writing it into a layer
        # still declaring its old CRS would silently mislabel every
        # feature -- stale data left alone is recoverable next refresh;
        # mislabelled data looks correct and is wrong. `target` is only
        # None while clearing derived tables with no grids left, which
        # has no CRS to compare against and every reason to proceed.
        if target is not None and layer.crs() != target:
            raise RuntimeError(
                f"refusing to refill {name!r}: its CRS ({layer.crs().authid()}) does not "
                f"match the package CRS ({target.authid()}); its own preparation must have "
                f"failed this cycle"
            )
        provider = layer.dataProvider()
        if not provider.truncate():
            raise RuntimeError(f"could not truncate {name}: {provider.error().message()}")
        if features:
            ok, _ = provider.addFeatures(features)
            if not ok:
                raise RuntimeError(f"could not write {name}: {provider.error().message()}")
        layer.updateExtents()
        layer.triggerRepaint()

    def feature_count(self, name: str) -> int:
        layer = self.layers[name]
        count = layer.featureCount()
        if count < 0:
            # Belt and braces alongside ensure_tables()'s reload(): the
            # GPKG driver's cached count can come back negative in cases
            # we haven't all named. Counting features directly is correct
            # regardless of why the cache is stale, and this is a handful
            # to a few thousand rows, never a reason to avoid it.
            count = sum(1 for _ in layer.getFeatures())
        return int(count)

    # ---- picks (authored; spec §4) ----------------------------------------
    def _picks_layer(self) -> QgsVectorLayer | None:
        layer = self.layers.get("picks")
        if layer is None or sip.isdeleted(layer):
            return None
        return layer

    # ---- picks: live edit tracking (Finding A) -----------------------------
    def _unbind_picks_signals(self) -> None:
        """Undo `_bind_picks_signals`, defensively.

        Called from `detach()` BEFORE `_commit_pending_edits()` -- see
        that call site's own comment for why unbinding first, rather than
        guarding `_on_picks_edited` itself, is the chosen fix for hazard 2
        (a buffered commit made during teardown re-entrantly emitting
        `picks_changed` for a site the session has already forgotten).

        Also called from `_save_picks_edits_before_rebuild`, before it
        commits the buffer ahead of a rebuild, for the reason given there,
        and from `_bind_picks_signals` itself, to release
        whatever was bound before attaching to the (possibly different)
        layer object now in `self.layers`. One signal at a time, each
        guarded by its own `sip.isdeleted` check and
        `contextlib.suppress(TypeError, RuntimeError)` -- the same shape
        `MapLink._rebind_layer` uses to disconnect a layer that reports
        as not-deleted while its underlying C++ object is already gone.
        Per-signal, not one `suppress` wrapping the whole loop: a
        `TypeError` (already disconnected) on the first signal must not
        skip the attempt on the other five.
        """
        layer = self._bound_picks
        if layer is not None and not sip.isdeleted(layer):
            for name in _PICKS_EDIT_SIGNALS:
                with contextlib.suppress(TypeError, RuntimeError):
                    getattr(layer, name).disconnect(self._on_picks_edited)
            with contextlib.suppress(TypeError, RuntimeError):
                layer.afterCommitChanges.disconnect(self._on_picks_committed)
        self._bound_picks = None

    def _bind_picks_signals(self) -> None:
        """(Re)bind the CURRENT `picks` layer's own edit signals to
        `_on_picks_edited`, so the profile tracks a delete/move/add/
        rollback made through QGIS's ordinary editing tools live -- not
        only when an unrelated `add_pick` happens to force a refresh
        (Finding A, M8 acceptance walkthrough).

        Tracks the bound layer in `self._bound_picks`, separately from
        `self.layers.get("picks")` -- the same shape, for the same
        reason, as `MapLink._rebind_layer`: `detach()` empties
        `self.layers` and `ensure_tables()`/`_rebuild_picks` open fresh
        layer OBJECTS (a site reopen, a CRS-driven picks rebuild, a
        layer removed from the legend by hand and reopened), so a
        connection made once and never renewed would point at a dead
        wrapper and silently stop updating the profile -- no error, the
        worst kind of stop.

        Called unconditionally at the end of `ensure_tables()`, whether
        or not the `picks` layer object actually changed this cycle:
        unbinding an already-unbound `None` and rebinding the SAME
        object nets exactly one connection, same as leaving it alone, so
        there is no need to track "did it change" separately just to
        skip a cheap no-op.
        """
        self._unbind_picks_signals()
        layer = self.layers.get("picks")
        self._bound_picks = layer
        if layer is not None and not sip.isdeleted(layer):
            for name in _PICKS_EDIT_SIGNALS:
                getattr(layer, name).connect(self._on_picks_edited)
            layer.afterCommitChanges.connect(self._on_picks_committed)

    def _on_picks_edited(self, *_: Any) -> None:
        """Any live edit-buffer change, commit or rollback on the `picks`
        layer -- see `_PICKS_EDIT_SIGNALS`/`_bind_picks_signals` for which
        six signals land here and why.

        `write_pick` cannot double this up with `Picks.add_pick`'s
        own `picks_changed` emission: it writes through
        `layer.dataProvider().addFeatures(...)` directly (parent module
        docstring rule 2), never through the edit buffer and never via
        `commitChanges`/`rollBack`, so none of the six signals bound here
        fire from an authored pick at all -- verified directly against
        this build, not assumed.

        Measured (a probe script, not assumed): committing or rolling
        back an add/delete pair can fire more than one of the six for a
        SINGLE user action. A plain `addFeature` then `commitChanges`
        fires `featureAdded` live, then `featureAdded` AGAIN plus
        `featuresDeleted` as the edit buffer swaps the buffered feature's
        temporary negative fid for the real one the provider assigned,
        plus `afterCommitChanges` itself -- four emissions for one save.
        Undoing a `deleteFeature` via `rollBack()` similarly replays as a
        `featureAdded` (the row comes back) ahead of `afterRollBack`.
        A geometry or attribute edit's own commit is clean by contrast:
        only `afterCommitChanges` fires in addition to the live signal.
        This is harmless, not a bug to chase: `_refresh_picks()` reads
        are idempotent, and this table holds a handful to the low
        thousands of rows (see `picks_for`'s own docstring) -- a few
        redundant, cheap reads triggered by one explicit save is a far
        better trade than de-duplication state whose only customer would
        ever be this one method.

        A Qt slot bound straight to a `QgsVectorLayer`'s own C++ signals:
        an escaping exception here would be swallowed (module docstring
        rule 4) rather than reaching the CI container's
        `qFatal()`-turned-abort, so this guards its own body and reports
        through the module's `_log` like every other slot in this file.
        """
        try:
            self.session.picks_changed.emit()
        except Exception as exc:  # noqa: BLE001 -- see this method's own docstring
            _log(
                f"could not notify the profile of a picks edit: {exc}",
                Qgis.MessageLevel.Critical,
            )

    def _on_picks_committed(self) -> None:
        """The picks layer's edits were just saved: put any pick the user
        dragged back on its line (line editing spec §4.4). Re-deriving waits
        for the commit, so while the layer is still in editing mode a
        dragged point shows where it was dropped.

        Emits nothing: following never changes a trace or a time, which is
        all the profile draws, and `_on_picks_edited` already announces the
        commit. A Qt slot, so it guards its own body (module docstring
        rule 4).
        """
        try:
            self.follow_lines()
        except Exception as exc:  # noqa: BLE001 -- see this method's own docstring
            _log(
                f"could not move the picks onto their lines after the save: {exc}",
                Qgis.MessageLevel.Critical,
            )

    # ---- picks: styling (Finding B) ----------------------------------------
    def _style_new_picks_table(self, path: str) -> None:
        """Style a `picks` table that was JUST created or JUST migrated --
        see `_style_picks` for the style itself and why it has to be
        saved into the GeoPackage rather than merely set on an in-memory
        layer object, and see this method's two call sites (`_ensure_table`
        for a brand new table, `_rebuild_picks` for a migrated one that
        carried no default style of its own across, #37) for why both
        cases reach here but an ordinary reopen of an already-current
        table never does.

        Opened here only long enough to set and save the style, then
        closed (`del`) before `ensure_tables()`'s own loop opens the real
        `QgsVectorLayer` that goes into `self.layers` -- not a second
        handle on a package QGIS already has open (parent module
        docstring rule 2): nothing has `picks` open at either call site,
        by construction (a fresh table has never been opened yet; a
        migrated one has its old handle dropped via `_drop_loaded_layer`
        earlier in `_rebuild_picks`, before the rename dance even
        starts).
        """
        layer = QgsVectorLayer(f"{path}|layername=picks", "picks", "ogr")
        if not layer.isValid():
            raise RuntimeError(
                f"could not open the picks table in {path} to style it after creating it"
            )
        self._style_picks(layer)
        del layer  # close the handle; ensure_tables() opens the real one next

    @staticmethod
    def _style_picks(layer: QgsVectorLayer) -> None:
        """Finding B (M8 acceptance walkthrough, reviewer's argument the
        author accepted): a filled circle in `PICK_COLOUR` -- the same
        colour the profile itself draws a pick in
        (`nsgeo_qgis.ui.profile_view.PICK_COLOUR`) -- with a white stroke
        so it reads over dark imagery, sized to be findable rather than a
        design exercise. QGIS's own default for a newly added layer is a
        single symbol in a RANDOM colour, which on a busy basemap can be
        a near-invisible dot: the difference between a pick *rendering*
        and rendering *findably*.

        Saved into the GeoPackage's own style storage
        (`saveStyleToDatabase(..., useAsDefault=True, ...)`), not merely
        `setRenderer()` on this one Python object: a plain `setRenderer()`
        only affects the `QgsVectorLayer` held for the life of THIS
        `SiteLayers`/session, so the very next time the package is opened
        (a new plugin session, a colleague's QGIS) it would fall back to
        a fresh, differently-random default the moment this object is
        released. Verified directly against this build: a brand new
        `QgsVectorLayer` opened against a table with a `useAsDefault`
        style saved this way picks it up on construction alone, with no
        code on this end to reload it.

        Called ONLY from the two paths that just created or just migrated
        the table (see `_style_new_picks_table`'s callers) -- never from
        a refill, unlike `_style_lines`/`_style_grids`. Those two
        reapply on every refill because the derived tables are fully
        regenerated every time; `picks` is user-editable, so doing the
        same here would silently discard the user's own symbology --
        saved into the GeoPackage the same way this method saves its own
        -- every single time they opened the site.
        """
        symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.GeometryType.PointGeometry)
        symbol.setColor(PICK_COLOUR)
        marker = symbol.symbolLayer(0)
        marker.setStrokeColor(QColor(255, 255, 255))
        marker.setStrokeWidth(0.4)
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        # Which save call, and why it is chosen at runtime rather than
        # hardcoded. Two earlier versions of this comment each reached a
        # true conclusion by a wrong route: first that
        # `saveStyleToDatabaseV2` is unavailable (it exists on this
        # 3.44.7 build), then that keeping the deprecated call is fine
        # "because the target is 3.44 LTR". The real constraint is
        # `metadata.txt`'s `qgisMinimumVersion=3.40`: V2 is documented
        # `versionadded:: 4.0`, so on the 3.40-3.43 builds this plugin
        # declares support for, calling it unconditionally would raise
        # AttributeError and leave the table unstyled -- while on this
        # build and later the deprecated call warns on every site
        # creation (measured: 200 DeprecationWarnings across the QGIS
        # tier against a baseline of zero, which is not the pristine
        # output this suite otherwise holds to).
        #
        # Feature-detecting satisfies both: no warning where V2 exists,
        # no AttributeError where it does not, and nothing to revisit
        # when the minimum version moves. The return shapes differ --
        # V2 gives (SaveStyleResults, msgError), the original gives
        # msgError alone -- so only the message is compared, which is
        # what both use to signal failure. The fallback branch has its
        # own test (`test_the_style_still_saves_on_a_qgis_without_
        # saveStyleToDatabaseV2`), since it cannot otherwise run here.
        save_v2 = getattr(layer, "saveStyleToDatabaseV2", None)
        if save_v2 is not None:
            _, err = save_v2("default", "nsgeo picks", True, "")
        else:  # QGIS < 4.0 without the V2 backport; see qgisMinimumVersion
            err = layer.saveStyleToDatabase("default", "nsgeo picks", True, "")
        if err:
            raise RuntimeError(f"could not save the picks layer's style: {err}")

    def _pick_point(self, pick: Pick) -> QgsPointXY | None:
        """The pick's position in the package CRS, or None when the line
        cannot be placed at all.

        Same path `refill_marks` uses for a mark, and for the same
        reason: the trace index IS the vertex index, so the pick lands
        exactly where the line is drawn rather than somewhere
        independently computed that could disagree with it.

        Called by `write_pick` for a new pick. `follow_lines` places the
        existing ones the same way (through `_clamped`) on every refresh, so
        a pick always sits where its line is drawn now (line editing spec
        §4.4).
        """
        site = self.session.site
        if site is None:
            return None
        if is_cut_key(pick.line_key):
            # A cut pick sits where its DISTANCE along the cut says, never at
            # its column (cut spec call 12).
            cut = self.session.cut_for_key(pick.line_key)
            return self._cut_point(cut, pick.distance_m)
        line = self.session.line_for_key(pick.line_key)
        coords = self._line_points(line, site.frames)
        if coords is None:
            return None
        return _clamped(coords, pick.trace)

    def _cut_point(self, cut: Cut, distance_m: float | None) -> QgsPointXY | None:
        """The point `distance_m` along `cut`, in the package CRS; None when
        the pick has no distance (a hand-digitised row)."""
        if distance_m is None:
            return None
        grid = self.session.grid(cut.grid_id)
        world = grid.to_world(np.asarray([cut.point_at(float(distance_m))], dtype=float))
        return self._points(world, grid.crs)[0]

    def write_pick(self, pick: Pick) -> int:
        """Write one authored pick through the loaded layer's data
        provider (parent spec §4.3 rule 2: never a second OGR handle on a
        package QGIS already has open).
        Returns the new row's fid, for the profile's undo history (#36).

        Raises rather than returning a flag. `picks` is the one table
        `survey.nsgeo.json` cannot regenerate, so a write that fails must
        say so loudly enough to reach the user -- `Picks.add_pick`
        deliberately does not emit `picks_changed` if this raises, and
        plugin_parts/profile_picks.py puts the message on the bar.
        """
        layer = self._writable_picks_layer()
        # `_writable_picks_layer` mirrors `_refill`'s identical guard, and for the identical
        # reason: `_pick_point` computes through `_line_points` ->
        # `_points`, which puts the point in `target`, so writing it into
        # a layer still declaring a stale CRS would silently mislabel it.
        # A grid's CRS changing (`replace_grid`) rebuilds every table;
        # if `_rebuild_picks` fails partway, `ensure_tables` logs
        # Critical and moves on, leaving exactly this stale-CRS layer
        # open here. The derived tables recover on their next refresh;
        # `picks` never does, so it needs the check `_refill` already
        # has, not a milder one.
        try:
            point = self._pick_point(pick)
        except KeyError:
            # `_pick_point` calls `session.line_for_key`, which raises
            # `KeyError` for a key that names no line. `add_pick` (M8
            # task 2) is expected to enforce "a pick targets the WORKING
            # line" before ever calling here, but this method's own
            # contract is "raises RuntimeError on any failure to write";
            # it must not depend on a caller's guard holding to keep it.
            kind = "cut" if is_cut_key(pick.line_key) else "line"
            raise RuntimeError(
                f"could not write the pick: no {kind} with key {pick.line_key!r}"
            ) from None
        if point is None:
            # Time is the truth and the pick is authored data with no
            # other source: a line with no geometry (a time-triggered
            # acquisition, or one whose grid is gone) still gets its pick
            # recorded, with a null geometry, and the log says why it
            # will not appear on the canvas. Refusing the write would
            # lose the one thing that cannot be recomputed.
            _log(
                f"{pick.line_key} cannot be placed on the map; its pick is recorded "
                f"but will not appear on the canvas"
            )
        feature = QgsFeature(layer.fields())
        if point is not None:
            feature.setGeometry(QgsGeometry.fromPointXY(point))
        # By field NAME against the layer's own fields, never positionally
        # against `_fields(spec)`: a GPKG table carries an implicit
        # leading "fid" that `spec` does not list, and attributes keyed
        # off a Fields object one short of the provider's own silently
        # land one column over. That was measured on this very table
        # during the package-naming migration -- a pick's `line_key` came
        # back as its `time_ns`.
        names = {f.name() for f in layer.fields()}
        for name, value in (
            ("line_key", self._filed_key(pick.line_key)),
            ("trace", int(pick.trace)),
            ("distance_m", pick.distance_m),
            ("time_ns", float(pick.time_ns)),
            ("zero_ns", pick.zero_ns),
            ("depth_m", pick.depth_m),
            ("velocity_m_ns", pick.velocity_m_ns),
            ("stack_json", pick.stack_json),
            ("note", pick.note),
            ("created", pick.created),
            ("feature_id", pick.feature_id),
            ("seq", pick.seq),
        ):
            if name in names:
                feature[name] = value  # None writes NULL
        ok, added = layer.dataProvider().addFeatures([feature])
        if not ok:
            raise RuntimeError(
                f"could not write the pick: {_provider_reason(layer.dataProvider())}"
            )
        layer.updateExtents()
        layer.triggerRepaint()
        return int(added[0].id())

    def _writable_picks_layer(self) -> QgsVectorLayer:
        """The picks layer, for a write: RuntimeError when no site is loaded, or when the
        layer still declares a CRS other than the package's (see `write_pick`)."""
        layer = self._picks_layer()
        if layer is None:
            raise RuntimeError("the picks table is not open; no site is loaded")
        target = self.crs()
        if target is not None and layer.crs() != target:
            raise RuntimeError(
                f"refusing to write to 'picks': its CRS ({layer.crs().authid()}) does not "
                f"match the package CRS ({target.authid()}); its own preparation must have "
                f"failed this cycle"
            )
        return layer

    def take_pick(self, fid: int) -> PickSnapshot:
        """Delete the committed row `fid` through the data provider and return what it
        held, for `put_back` (#36). The row leaves the layer's selection. KeyError when
        no committed row has that fid or it is not a readable pick; RuntimeError when the
        delete fails, in which case the row is untouched."""
        layer = self._picks_layer()
        if layer is None:
            raise RuntimeError("the picks table is not open; no site is loaded")
        provider = layer.dataProvider()
        request = QgsFeatureRequest().setFilterFids([int(fid)])
        feature = next(iter(provider.getFeatures(request)), None)
        row = None if feature is None else self._pick_row(feature)
        if feature is None or row is None:
            raise KeyError(f"no saved pick with id {fid}")
        names = [f.name() for f in provider.fields() if f.name() != "fid"]
        geometry = feature.geometry()
        snapshot = PickSnapshot(
            fid=int(fid),
            pick=row.pick,
            attributes={n: feature[n] for n in names},
            geometry_wkb=None if geometry.isNull() else bytes(geometry.asWkb()),
        )
        if not provider.deleteFeatures([int(fid)]):
            raise RuntimeError(f"could not delete the pick: {_provider_reason(provider)}")
        layer.deselect(int(fid))
        layer.updateExtents()
        layer.triggerRepaint()
        return snapshot

    def put_back(self, snapshot: PickSnapshot) -> int:
        """Write a row `take_pick` took out back into the table, with every attribute it
        had, and return its new fid (#36). Placed where its line or cut puts it now, as a
        new pick would be; the saved geometry only when it cannot be placed. A column
        dropped since is skipped. RuntimeError when the write fails."""
        layer = self._writable_picks_layer()
        provider = layer.dataProvider()
        feature = QgsFeature(provider.fields())
        try:
            point = self._pick_point(snapshot.pick)
        except KeyError:  # its line or cut is gone: keep where it was
            point = None
        if point is not None:
            feature.setGeometry(QgsGeometry.fromPointXY(point))
        elif snapshot.geometry_wkb is not None:
            geometry = QgsGeometry()
            geometry.fromWkb(snapshot.geometry_wkb)
            feature.setGeometry(geometry)
        names = {f.name() for f in provider.fields()}
        for name, value in snapshot.attributes.items():
            if name in names:
                feature[name] = value
        ok, added = provider.addFeatures([feature])
        if not ok:
            raise RuntimeError(f"could not put the pick back: {_provider_reason(provider)}")
        layer.updateExtents()
        layer.triggerRepaint()
        return int(added[0].id())

    def picks_for(self, key: str) -> list[Pick]:
        """Every pick on `key`, ordered by (trace, time).

        A plain scan rather than a `QgsFeatureRequest` filter expression:
        a line key is a relative POSIX path and can legitimately contain
        a quote, and the quoting bug that would cause is silent and
        occasional. Picks number in the handful to the low thousands, so
        the scan is not a cost worth that risk.

        Final review, Minor 4: this read went through `feature["line_key"]`
        directly, the one read in the pick path not routed through
        `_attr` -- a table opened onto a pre-M8 schema still has
        `line_key` (it isn't one of the two M8-added columns), but
        `_row_to_pick` right below already reads every field through
        `_attr` for the general case, and a plain `feature[name]` raises
        `KeyError` for ANY field the layer's schema doesn't happen to
        carry. Routed through `_attr` for the same reason and for
        consistency with its neighbour, not because a concrete failure
        was found here.
        """
        return [pick for _, pick in self.pick_ids_for(key)]

    def pick_ids_for(self, key: str) -> list[tuple[int, Pick]]:
        """`picks_for` with each pick's fid, in the same order (#36). Read through the
        layer, so a row added in QGIS's editing mode is here with its negative fid."""
        layer = self._picks_layer()
        if layer is None:
            return []
        picks = []
        for feature in layer.getFeatures():
            if self._key_of(feature) != key:
                continue
            pick = self._row_to_pick(feature, key)
            if pick is not None:
                picks.append((int(feature.id()), pick))
        picks.sort(key=lambda fp: (fp[1].trace, fp[1].time_ns))
        return picks

    def _row_to_pick(self, feature: QgsFeature, key: str) -> Pick | None:
        """One `picks` row as a `Pick`, or None if the row cannot be one.

        `picks` is deliberately editable in QGIS, so a user can digitise a
        point into it with the ordinary tools and leave the attributes
        blank. `float(NULL)` raises, and this is read from a Qt slot --
        which means the CI container turns it into `qFatal()` and aborts
        the whole job. Skipping the row and naming it is the only safe
        answer; refusing to read the layer at all would hide every good
        pick because of one bad one.

        Every read goes through `_attr`, not `feature[name]` directly, for
        the same reason `write_pick` checks `if name in names`: a layer
        opened onto a pre-M8 `picks` table (see `_attr`'s own docstring)
        has no `feature_id`/`seq` fields at all, and this must degrade to
        "unknown", not `KeyError`.
        """
        trace, time_ns = _attr(feature, "trace"), _attr(feature, "time_ns")
        if trace == NULL or time_ns == NULL:
            _log(f"a pick on {key} has no trace or time and was skipped; edit or delete it")
            return None
        seq = _attr(feature, "seq")
        return Pick(
            line_key=key,
            trace=int(trace),
            time_ns=float(time_ns),
            distance_m=_as_float(_attr(feature, "distance_m")),
            depth_m=_as_float(_attr(feature, "depth_m")),
            velocity_m_ns=_as_float(_attr(feature, "velocity_m_ns")),
            stack_json=_as_str(_attr(feature, "stack_json")),
            note=_as_str(_attr(feature, "note")),
            created=_as_str(_attr(feature, "created")),
            feature_id=_as_opt_str(_attr(feature, "feature_id")),
            seq=None if seq == NULL else int(seq),
            zero_ns=_as_float(_attr(feature, "zero_ns")),
        )

    # ---- features and pick membership (M16 B) -------------------------------
    def picks_in_open_transaction(self) -> bool:
        """True while the picks layer is in editing mode and the project groups its layers' edits
        into transactions: a write to the package then lands inside the user's open transaction
        (and "database is locked", or a Discard that undoes it)."""
        layer = self._picks_layer()
        if layer is None or not layer.isEditable():
            return False
        return _groups_transactions(self.project)

    def features_available(self) -> bool:
        """Whether the `features` table is open: when it is not, `feature_records()` is empty
        for want of reading, not because there are no features."""
        layer = self._features_layer()
        return layer is not None and layer.isValid()

    def _features_layer(self) -> QgsVectorLayer | None:
        layer = self._features
        if layer is None or sip.isdeleted(layer):
            return None
        return layer

    def selected_pick_ids(self) -> list[int]:
        """The fids selected on the picks layer, in order. Unsaved rows (added
        in QGIS's editing mode) have negative fids; `pick_rows` leaves them out
        and the caller counts them."""
        layer = self._picks_layer()
        return [] if layer is None else sorted(layer.selectedFeatureIds())

    def select_picks(self, fids: Iterable[int]) -> None:
        """Make `fids` (picks-layer fids) the picks layer's selection, as QGIS's own Select
        tool would; an empty list clears it."""
        layer = self._picks_layer()
        if layer is not None:
            layer.selectByIds(sorted({int(f) for f in fids}))

    def unsaved_among(self, fids: Iterable[int]) -> set[int]:
        """The `fids` the picks layer holds only in its edit buffer: rows added
        there (negative fids), and saved rows with a pending attribute or
        geometry change or a pending delete. Their saved values are not what
        the user sees, so a surface must not be built from them."""
        wanted = {int(f) for f in fids}
        out = {f for f in wanted if f < 0}
        layer = self._picks_layer()
        buffer = None if layer is None else layer.editBuffer()
        if buffer is not None:
            pending = (
                set(buffer.changedAttributeValues())
                | set(buffer.changedGeometries())
                | set(buffer.deletedFeatureIds())
            )
            out |= wanted & pending
        return out

    def pick_rows(self, fids: Iterable[int]) -> list[PickRow]:
        """The committed, readable rows among `fids` as `PickRow`s, by fid. An
        unsaved, deleted or unreadable row is simply absent, so `len(result) <
        len(fids)` says some could not be used; `unreadable_pick_ids` tells
        which of the absent ones are saved rows with no trace or time."""
        layer = self._picks_layer()
        wanted = sorted({int(f) for f in fids if int(f) >= 0})
        if layer is None or not wanted:
            return []
        request = QgsFeatureRequest().setFilterFids(wanted)
        return [
            row for row in map(self._pick_row, layer.dataProvider().getFeatures(request)) if row
        ]

    def unreadable_pick_ids(self, fids: Iterable[int]) -> set[int]:
        """The committed rows among `fids` that cannot be a `Pick` (no trace or
        time: a point digitised by hand with blank attributes)."""
        layer = self._picks_layer()
        wanted = sorted({int(f) for f in fids if int(f) >= 0})
        if layer is None or not wanted:
            return set()
        request = QgsFeatureRequest().setFilterFids(wanted)
        return {
            f.id()
            for f in layer.dataProvider().getFeatures(request)
            if _attr(f, "trace") == NULL or _attr(f, "time_ns") == NULL
        }

    def _pick_row(self, feature: QgsFeature) -> PickRow | None:
        # Checked here too so a read made only to count never logs a line per
        # unreadable row (`_row_to_pick` logs, for the reads that skip a row).
        if _attr(feature, "trace") == NULL or _attr(feature, "time_ns") == NULL:
            return None
        pick = self._row_to_pick(feature, self._key_of(feature))
        if pick is None:
            return None
        geometry = feature.geometry()
        point = None
        if not geometry.isNull() and not geometry.isEmpty():
            xy = geometry.asPoint()
            point = (xy.x(), xy.y())
        return PickRow(feature.id(), pick, point)

    def members_by_feature(self) -> dict[str, list[PickRow]]:
        """Every committed pick that belongs to a feature, by feature id, in one scan. A
        pick lists its surfaces in `feature_id` (ids joined by ";"), so it appears under
        each. An id that names no record in `features` is ignored (a deleted surface's
        leftovers are not members of anything)."""
        layer = self._picks_layer()
        if layer is None:
            return {}
        known = {r.feature_id for r in self.feature_records()}
        out: dict[str, list[PickRow]] = {}
        for feature in layer.dataProvider().getFeatures():
            listed = [
                i for i in feature_ids(_as_opt_str(_attr(feature, "feature_id"))) if i in known
            ]
            if not listed:
                continue
            row = self._pick_row(feature)
            if row is not None:
                for fid in listed:
                    out.setdefault(fid, []).append(row)
        return out

    def _edit_pick_features(
        self,
        fids: Iterable[int] | None,
        change: Callable[[tuple[str, ...]], tuple[str, ...]],
    ) -> int:
        """Rewrite the surface list of committed rows `fids` (None: every row) with `change`,
        read raw from the provider, as one `changeAttributeValues` through the provider:
        the edit buffer is never read or changed, so a note typed in editing mode survives.
        Rows whose list does not change are not written. Returns the rows changed. Raises
        RuntimeError if the write fails."""
        layer = self._picks_layer()
        if layer is None:
            raise RuntimeError("the picks table is not open; no site is loaded")
        provider = layer.dataProvider()
        index = provider.fieldNameIndex("feature_id")
        if index < 0:
            raise RuntimeError("the picks table has no feature_id field")
        if fids is None:
            request = QgsFeatureRequest()
        else:
            wanted = sorted({int(f) for f in fids if int(f) >= 0})
            if not wanted:
                return 0
            request = QgsFeatureRequest().setFilterFids(wanted)
        changes: dict[int, dict[int, Any]] = {}
        for feature in provider.getFeatures(request):
            raw = _as_opt_str(_attr(feature, "feature_id"))
            before = feature_ids(raw)
            after = change(before)
            if after != before:
                joined = join_feature_ids(after)
                changes[int(feature.id())] = {index: NULL if joined is None else joined}
        if not changes:
            return 0
        if not provider.changeAttributeValues(changes):
            raise RuntimeError(f"could not update the picks: {_provider_reason(provider)}")
        layer.triggerRepaint()
        return len(changes)

    def add_pick_feature(self, fids: Iterable[int], feature_id: str) -> int:
        """Add `feature_id` to the surfaces of committed rows `fids`; the others they are in
        stay. Returns the rows changed (a row already in it is not written)."""
        return self._edit_pick_features(
            fids, lambda ids: ids if feature_id in ids else (*ids, feature_id)
        )

    def remove_pick_feature(self, fids: Iterable[int], feature_id: str) -> int:
        """Take `feature_id` out of the surfaces of committed rows `fids`; returns the rows
        changed."""
        return self._edit_pick_features(fids, lambda ids: tuple(i for i in ids if i != feature_id))

    def _feature_fid(self, feature_id: str) -> int:
        layer = self._features_layer()
        if layer is not None:
            for feature in layer.dataProvider().getFeatures():
                if _as_str(_attr(feature, "feature_id")) == feature_id:
                    return int(feature.id())
        raise KeyError(f"no feature with id {feature_id!r}")

    def clear_pick_feature(self, feature_id: str) -> int:
        """Take `feature_id` out of every committed row that lists it, read raw (not through
        `_row_to_pick`), so a row with a blank time that was once a member cannot keep naming
        a deleted surface. The row's other surfaces stay. Returns the rows changed."""
        return self._edit_pick_features(None, lambda ids: tuple(i for i in ids if i != feature_id))

    def feature_records(self) -> list[FeatureRecord]:
        """Every row of `features`, oldest first."""
        layer = self._features_layer()
        if layer is None:
            return []
        names = [f.name() for f in layer.fields() if f.name() != "fid"]
        records = [
            FeatureRecord.from_row({n: _as_str(_attr(f, n)) for n in names})
            for f in layer.dataProvider().getFeatures()
        ]
        return records

    def write_feature(self, record: FeatureRecord) -> None:
        layer = self._features_layer()
        if layer is None:
            raise RuntimeError(
                "the features table is not available: "
                + (self._features_problem or "no site with a grid is loaded")
            )
        feature = QgsFeature(layer.fields())
        for name, value in record.to_row().items():
            feature[name] = value
        ok, _ = layer.dataProvider().addFeatures([feature])
        if not ok:
            raise RuntimeError(
                f"could not write the feature: {_provider_reason(layer.dataProvider())}"
            )

    def update_feature(
        self, feature_id: str, *, name: str | None = None, settings: Any = None
    ) -> None:
        """Change a record's name and/or settings. KeyError for an unknown id."""
        layer = self._features_layer()
        fid = self._feature_fid(feature_id)
        assert layer is not None
        provider = layer.dataProvider()
        values: dict[int, Any] = {}
        if name is not None:
            values[provider.fieldNameIndex("name")] = name
        if settings is not None:
            values[provider.fieldNameIndex("settings_json")] = settings_json(settings)
        if values and not provider.changeAttributeValues({fid: values}):
            raise RuntimeError(f"could not update the feature: {_provider_reason(provider)}")

    def remove_feature(self, feature_id: str) -> None:
        """Delete the record only; its picks keep their `feature_id` until the
        caller clears it (`members_by_feature` ignores such leftovers)."""
        layer = self._features_layer()
        fid = self._feature_fid(feature_id)
        assert layer is not None
        if not layer.dataProvider().deleteFeatures([fid]):
            raise RuntimeError(
                f"could not delete the feature: {_provider_reason(layer.dataProvider())}"
            )

    # ---- derived tables ---------------------------------------------------
    def refill_grids(self) -> None:
        site = self.session.site
        assert site is not None
        feats = []
        for grid in site.grids:
            local = np.array(
                [[0.0, 0.0], [grid.size_x, 0.0], [grid.size_x, grid.size_y], [0.0, grid.size_y]]
            )
            ring = self._points(grid.to_world(local), grid.crs)
            f = QgsFeature(self.layers["grids"].fields())
            f.setGeometry(QgsGeometry.fromPolygonXY([ring]))
            f["grid_id"] = grid.id
            f["azimuth"] = grid.azimuth
            f["size_x"] = grid.size_x
            f["size_y"] = grid.size_y
            f["default_spacing"] = grid.default_spacing
            f["velocity_json"] = json.dumps(grid.velocity.to_dict()) if grid.velocity else ""
            feats.append(f)
        self._refill("grids", feats)
        self._style_grids()

    def refill_lines(self) -> None:
        site = self.session.site
        assert site is not None
        feats = []
        keys = self.session.keys()
        for key in keys:
            line = self.session.line_for_key(key)
            coords = self._line_points(line, site.frames)
            if coords is None:
                continue  # no grid or track, or unplaceable (e.g. time-triggered): degrade
            f = QgsFeature(self.layers["lines"].fields())
            f.setGeometry(QgsGeometry.fromPolylineXY(coords))
            p: Any = line.placement
            f["line_key"] = key
            f["label"] = p.label or ""
            f["n_traces"] = int(line.n_traces)
            f["antenna"] = line.header.antenna
            f["file_name"] = line.path.name
            if isinstance(p, TrackPlacement):
                # P12: the tape-only fields stay NULL; the length is walked.
                walked = line.distance_along()
                f["grid_id"] = p.grid_id or ""
                f["length_m"] = float(walked[-1] - walked[0]) if len(walked) else 0.0
                f["placed_by"] = "gps"
                f["without_rtk_m"] = float(sum(b.metres for b in p.bridges()))
            else:
                f["grid_id"] = p.grid_id
                f["axis"] = p.axis
                f["offset_m"] = float(p.offset)
                f["start_along_m"] = float(p.start_along)
                f["direction"] = int(p.direction)
                f["length_m"] = float(line.n_traces / line.header.traces_per_metre)
                f["placed_by"] = "tape"
            feats.append(f)
        self._refill("lines", feats)
        self._style_lines()
        self._hide_when_lines_crowd("lines")

    def refill_marks(self) -> None:
        site = self.session.site
        assert site is not None
        feats = []
        keys = self.session.keys()
        for key in keys:
            line = self.session.line_for_key(key)
            try:
                info = read_dzx(line.path)
            except DzxError:
                continue
            if info is None or not info.marks:
                continue
            coords = self._line_points(line, site.frames)
            if coords is None:
                continue  # unplaceable line; its marks have nowhere to go either
            for mark in info.marks:
                idx = max(0, min(mark.scan, line.n_traces - 1))
                f = QgsFeature(self.layers["marks"].fields())
                f.setGeometry(QgsGeometry.fromPointXY(coords[idx]))
                f["line_key"] = key
                f["scan"] = int(mark.scan)
                f["kind"] = mark.kind
                f["name"] = mark.name
                feats.append(f)
        self._refill("marks", feats)
        self._hide_when_lines_crowd("marks")

    def refill_rtk_gaps(self) -> None:
        """P12: one feature per bridge of each GPS line, and one per end run
        over `END_LIMIT_M`, along the line's own trace positions."""
        site = self.session.site
        assert site is not None
        if "rtk_gaps" not in self.layers:
            return  # a site with no GPS line has no gap layer
        layer_fields = self.layers["rtk_gaps"].fields()
        feats = []

        def add(
            key: str, kind: str, coords: list[QgsPointXY], a: int, b: int, metres: float
        ) -> None:
            if len(coords) < 2:
                return
            f = QgsFeature(layer_fields)
            f.setGeometry(QgsGeometry.fromPolylineXY(coords))
            f["line_key"] = key
            f["kind"] = kind
            f["first_trace"] = int(a)
            f["last_trace"] = int(b)
            f["metres"] = float(metres)
            feats.append(f)

        keys = self.session.keys()
        for key in keys:
            line = self.session.line_for_key(key)
            p = line.placement
            if not isinstance(p, TrackPlacement):
                continue
            bridges = p.bridges()
            start_m, end_m = line.end_runs()
            long_start, long_end = start_m > END_LIMIT_M, end_m > END_LIMIT_M
            if not (bridges or long_start or long_end):
                continue
            coords = self._line_points(line, site.frames)
            if coords is None:
                continue
            last = line.n_traces - 1
            for bridge in bridges:
                a, b = max(bridge.first_trace, 0), min(bridge.last_trace, last)
                add(
                    key,
                    "bridge",
                    coords[a : b + 1],
                    bridge.first_trace,
                    bridge.last_trace,
                    bridge.metres,
                )
            anchors = p.anchors()
            if long_start:
                first = min(anchors[0].trace, last)
                add(key, "start", coords[: first + 1], 0, anchors[0].trace, start_m)
            if long_end:
                at = max(anchors[-1].trace, 0)
                add(key, "end", coords[at:], anchors[-1].trace, last, end_m)
        self._refill("rtk_gaps", feats)
        self._style_rtk_gaps()

    # ---- Trim traces on the map (#241, spec §4.1-§4.2, C7) ----------------
    def follow_trim(self, profile_dock: Any) -> None:
        """Circle the open line's suggestions while `profile_dock`'s Trim traces is on. The
        dashed trimmed stretches follow `trims_changed` and are drawn on or off."""
        self._trim_dock = profile_dock
        profile_dock.trim_mode_changed.connect(self._on_trim_layers_changed)
        profile_dock.suggestions_ready.connect(self._on_trim_layers_changed)
        self.session.line_opened.connect(self._on_trim_layers_changed)

    def _on_trims_changed(self, _key: str) -> None:
        self._guarded(self.refill_trimmed)
        self._guarded(self.refill_suggestions)

    def _on_trim_layers_changed(self, *_: Any) -> None:
        self._guarded(self.refill_suggestions)

    @staticmethod
    def _guarded(fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 -- see rule 4 above
            _log(f"could not draw the trim layers: {exc}", Qgis.MessageLevel.Critical)

    def refill_trimmed(self) -> None:
        """One feature per trimmed stretch, on the line's own vertices `first..last`
        (original trace numbers), drawn dashed over the line."""
        site = self.session.site
        if site is None or self.crs() is None:
            self._drop_overlay(TRIMMED_LAYER_NAME)
            return
        feats: list[tuple[list[QgsPointXY], str, int, int]] = []
        for key in self.session.keys():  # noqa: SIM118 -- SiteSession.keys()
            line = self.session.line_for_key(key)
            if not line.trims:
                continue
            coords = self._line_points(line, site.frames)
            if coords is None:
                continue
            for t in line.trims:
                part = coords[max(t.first, 0) : t.last + 1]
                if len(part) >= 2:
                    feats.append((part, key, t.first, t.last))
                elif part:  # a single trace: a stub, so it still shows
                    feats.append(([part[0], part[0]], key, t.first, t.last))
        self._fill_overlay(
            TRIMMED_LAYER_NAME,
            "LineString",
            [(QgsGeometry.fromPolylineXY(c), k, a, b) for c, k, a, b in feats],
            self._style_trimmed,
        )

    def refill_suggestions(self) -> None:
        """A circle at the middle of each undecided suggestion on the open line, while
        Trim traces is on; none otherwise."""
        site = self.session.site
        dock = self._trim_dock
        key = self.session.current_key
        if (
            site is None
            or dock is None
            or not dock.trim_mode
            or not key
            or is_cut_key(key)
            or self.crs() is None
        ):
            self._drop_overlay(SUGGESTED_LAYER_NAME)
            return
        try:
            line = self.session.line_for_key(key)
        except KeyError:
            self._drop_overlay(SUGGESTED_LAYER_NAME)
            return
        service = dock.suggestion_service  # re-fetched: a site close replaces it
        found = service.suggestions(key)
        if found is None:
            service.request([key])  # may answer at once, and so come back through `ready`
            found = service.suggestions(key)
        coords = self._line_points(line, site.frames) if found else None
        feats = []
        if coords:
            for s in found or []:
                mid = min(max((s.first + s.last) // 2, 0), len(coords) - 1)
                feats.append((QgsGeometry.fromPointXY(coords[mid]), key, s.first, s.last))
        self._fill_overlay(SUGGESTED_LAYER_NAME, "Point", feats, self._style_suggested)

    def _overlay_alive(self, name: str) -> QgsVectorLayer | None:
        layer = self._overlays.get(name)
        if layer is None:
            return None
        if sip.isdeleted(layer) or self.project.mapLayer(layer.id()) is None:
            del self._overlays[name]
            return None
        return layer

    def _fill_overlay(
        self,
        name: str,
        kind: str,
        feats: list[tuple[QgsGeometry, str, int, int]],
        style: Callable[[QgsVectorLayer], None],
    ) -> None:
        if not feats:
            self._drop_overlay(name)
            return
        crs = self.crs()
        assert crs is not None
        layer = self._overlay_alive(name)
        if layer is None:
            uri = (
                f"{kind}?crs={crs.authid()}"
                "&field=line_key:string&field=first_trace:integer&field=last_trace:integer"
            )
            options = QgsVectorLayer.LayerOptions()
            options.skipCrsValidation = True
            layer = QgsVectorLayer(uri, name, "memory", options)
            if not layer.isValid():
                raise RuntimeError(f"could not make the {name!r} layer")
            if not crs.authid():
                layer.setCrs(crs)
            # Rebuilt from the trims on every refill: nothing to lose on exit.
            layer.setCustomProperty("skipMemoryLayersCheck", 1)
            layer.setReadOnly(True)
            without_layer_flag(layer, QgsMapLayer.LayerFlag.Identifiable)
            style(layer)
            self.project.addMapLayer(layer, False)
            self._insert_overlay(layer, top=name == SUGGESTED_LAYER_NAME)
            self._overlays[name] = layer
        provider = layer.dataProvider()
        provider.truncate()
        out = []
        for geometry, key, first, last in feats:
            f = QgsFeature(layer.fields())
            f.setGeometry(geometry)
            f["line_key"] = key
            f["first_trace"] = int(first)
            f["last_trace"] = int(last)
            out.append(f)
        provider.addFeatures(out)
        layer.updateExtents()
        layer.triggerRepaint()

    def _insert_overlay(self, layer: QgsVectorLayer, *, top: bool) -> None:
        """Circles on top of the site's group; the dashed stretches just above `lines`."""
        group = self.group
        if group is None:
            self.project.layerTreeRoot().insertLayer(0, layer)
            return
        lines = self.layers.get("lines")
        node = None if top or lines is None or sip.isdeleted(lines) else group.findLayer(lines.id())
        if node is None or node.parent() is None:
            group.insertLayer(0, layer)
            return
        parent = node.parent()
        parent.insertLayer(parent.children().index(node), layer)

    def _drop_overlay(self, name: str) -> None:
        layer = self._overlays.pop(name, None)
        if layer is not None and not sip.isdeleted(layer):
            self.project.removeMapLayer(layer.id())

    def _drop_overlays(self) -> None:
        for name in list(self._overlays):
            self._drop_overlay(name)

    @staticmethod
    def _style_trimmed(layer: QgsVectorLayer) -> None:
        # Dashed (spec C7), heavier and darker than the survey lines it overlies, whose own
        # dash is long; this one is short and close, so a trimmed stretch reads at a glance.
        symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.GeometryType.LineGeometry)
        symbol.setColor(QColor(TRIMMED_COLOUR))
        symbol.setWidth(0.6)
        stroke = symbol.symbolLayer(0)
        stroke.setUseCustomDashPattern(True)
        stroke.setCustomDashVector([1.0, 0.8])  # mm on, mm off
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))

    @staticmethod
    def _style_suggested(layer: QgsVectorLayer) -> None:
        symbol = QgsMarkerSymbol.createSimple(
            {
                "name": "circle",
                "color": "0,0,0,0",
                "outline_color": SUGGESTION_COLOUR,
                "outline_width": "0.6",
                "size": "5",
            }
        )
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))

    def _style_rtk_gaps(self) -> None:
        # Dotted and heavier than the survey lines, above them, in a colour no
        # grid or cut uses. Not identifiable and in no selection slot of
        # `MapLink`, so a click on a gap never navigates.
        layer = self.layers.get("rtk_gaps")
        if layer is None:
            return
        symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.GeometryType.LineGeometry)
        symbol.setColor(QColor(RTK_GAP_COLOUR))
        symbol.setWidth(0.8)
        stroke = symbol.symbolLayer(0)
        stroke.setUseCustomDashPattern(True)
        stroke.setCustomDashVector([0.5, 1.0])  # mm on, mm off
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        without_layer_flag(layer, QgsMapLayer.LayerFlag.Identifiable)
        layer.triggerRepaint()

    def refresh_cuts(self) -> None:
        """`cuts_changed`: refill the cuts table alone (#171 §2).

        Adding, renaming or deleting a cut moves no grid, line, mark or pick,
        so `refresh`'s other refills and its `follow_lines` over every pick
        would be waste. Without a cuts table to refill (none made yet, or
        removed from the legend by hand) the whole `refresh` runs instead,
        which makes it. A grid removal that takes cuts with it also sends
        `grids_changed`, whose `refresh` covers everything else.

        A slot on a Qt signal: it reports rather than raises.
        """
        site = self.session.site
        if site is None:
            return
        if "cuts" not in self.layers or self.crs() is None:
            self.refresh()
            return
        try:
            self.refill_cuts()
        except Exception as exc:  # noqa: BLE001 -- see rule 4 above
            _log(f"could not refill 'cuts': {exc}", Qgis.MessageLevel.Critical)

    def refill_cuts(self) -> None:
        site = self.session.site
        assert site is not None
        feats = []
        for cut in site.cuts:
            grid = self.session.grid(cut.grid_id)
            world = grid.to_world(np.asarray(cut.vertices, dtype=float))
            f = QgsFeature(self.layers["cuts"].fields())
            f.setGeometry(QgsGeometry.fromPolylineXY(self._points(world, grid.crs)))
            f["cut_key"] = cut.key
            f["name"] = cut.name
            f["grid_id"] = cut.grid_id
            f["length_m"] = float(cut.length_m)
            feats.append(f)
        self._refill("cuts", feats)
        self._style_cuts()

    def _style_cuts(self) -> None:
        # Solid and heavier than the dashed survey lines, in one colour that
        # no grid colour uses, so a cut reads as something drawn on top of the
        # survey rather than part of it (cut spec §4.8).
        layer = self.layers["cuts"]
        symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.GeometryType.LineGeometry)
        symbol.setColor(QColor(CUT_COLOUR))
        symbol.setWidth(0.6)
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        settings = QgsPalLayerSettings()
        settings.fieldName = "name"
        settings.placement = Qgis.LabelPlacement.Line
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        layer.triggerRepaint()

    def _style_lines(self) -> None:
        site = self.session.site
        assert site is not None
        categories = []
        for i, grid in enumerate(site.grids):
            # #66: thin and dashed, so the slice or imagery under a grid
            # shows between the lines and through the gaps. Chosen by eye
            # from renders over a real slice; 0.5 mm solid covered too much.
            symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.GeometryType.LineGeometry)
            symbol.setColor(QColor(GRID_COLOURS[i % len(GRID_COLOURS)]))
            symbol.setWidth(0.2)
            stroke = symbol.symbolLayer(0)
            stroke.setUseCustomDashPattern(True)
            stroke.setCustomDashVector([3.0, 2.0])  # mm on, mm off
            categories.append(QgsRendererCategory(grid.id, symbol, grid.id))
        # M17a: a GPS line has no grid; its feature carries grid_id "". The
        # row is only there when such a line is, so a tape-only site's legend
        # is as it always was.
        keys = self.session.keys()
        if not any(
            isinstance(self.session.line_for_key(k).placement, TrackPlacement) for k in keys
        ):
            self.layers["lines"].setRenderer(QgsCategorizedSymbolRenderer("grid_id", categories))
            self.layers["lines"].triggerRepaint()
            return
        symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.GeometryType.LineGeometry)
        symbol.setColor(QColor(NO_GRID_COLOUR))
        symbol.setWidth(0.2)
        stroke = symbol.symbolLayer(0)
        stroke.setUseCustomDashPattern(True)
        stroke.setCustomDashVector([3.0, 2.0])
        categories.append(QgsRendererCategory("", symbol, "No grid"))
        self.layers["lines"].setRenderer(QgsCategorizedSymbolRenderer("grid_id", categories))
        self.layers["lines"].triggerRepaint()

    def _hide_when_lines_crowd(self, name: str) -> None:
        """Hide table `name` beyond the map scale at which the site's most
        closely spaced lines start to run together."""
        spacings = set()
        keys = self.session.keys()
        loose: list[Any] = []  # GPS lines in no grid: their spacing is measured (#222)
        for key in keys:
            line = self.session.line_for_key(key)
            grid = self.session.grid_for_line(line)
            if grid is not None:
                spacings.add(grid.default_spacing)
            elif isinstance(line.placement, TrackPlacement) and line.placement.grid_id is None:
                loose.append(line.trace_coords({}))
        if len(loose) >= 2:
            measured = measure_spacing(loose)
            if measured is not None:
                spacings.add(measured)
        layer = self.layers[name]
        if not spacings:
            layer.setScaleBasedVisibility(False)
            return
        # QGIS's "minimum" scale is the most zoomed-out one shown, as a
        # scale denominator; 0 as the maximum leaves zooming in unlimited.
        layer.setMinimumScale(HIDE_LINES_BEYOND_SCALE_PER_M * min(spacings))
        layer.setMaximumScale(0.0)
        layer.setScaleBasedVisibility(True)

    def _style_grids(self) -> None:
        # An unfilled outline: the grid is a reference frame drawn over
        # imagery and basemaps, and an opaque fill would hide the ground the
        # user is judging its placement against. Solid, so it does not read
        # like the dashed survey lines inside it (#66). Categorised by
        # `grid_id` and indexed by position in `site.grids`, same as
        # `_style_lines()` above, but offset by `_GRID_OUTLINE_OFFSET` so a
        # grid's outline colour is never the same as its own lines' colour
        # (see the M5 follow-up note by `GRID_COLOURS` above) -- the two
        # are still associated by position, just no longer by identical
        # hue.
        site = self.session.site
        assert site is not None
        categories = []
        for i, grid in enumerate(site.grids):
            symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.GeometryType.PolygonGeometry)
            outline = symbol.symbolLayer(0)
            outline.setBrushStyle(Qt.BrushStyle.NoBrush)
            outline.setStrokeStyle(Qt.PenStyle.SolidLine)
            colour_index = (i + _GRID_OUTLINE_OFFSET) % len(GRID_COLOURS)
            outline.setStrokeColor(QColor(GRID_COLOURS[colour_index]))
            outline.setStrokeWidth(0.4)
            categories.append(QgsRendererCategory(grid.id, symbol, grid.id))
        self.layers["grids"].setRenderer(QgsCategorizedSymbolRenderer("grid_id", categories))
        self.layers["grids"].triggerRepaint()


def line_for_feature(session: SiteSession, feature: QgsFeature) -> Line:
    """The session line a `lines` feature represents."""
    return session.line_for_key(str(feature["line_key"]))
