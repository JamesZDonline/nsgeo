"""What the Slices page remembers for the open site, and the preset an import starts on.

Holds `SliceChoices`, which `SiteSession.__init__` builds and keeps as
`session.slice_choices`. For each grid it keeps the grid's slice source in
`site.slice_sources`: its Slices preset and lines (`remember_slice_source`),
its resolution (`remember_slice_resolution`, #71), its 3-D settings
(`remember_volume`), its QGIS 3-D depth stretch and its gain. For Whole site
it keeps the grids, transform and normalisation (`set_site_view`) and the
resolution (`remember_site_resolution`); for each slice scope (a grid, Whole
site, mag), the slice's colours (`set_slice_colours`, #180). It also holds
the preset an import starts on (`import_preset`, `remember_import_preset`).
A change to a grid's slice source is announced on the session's
`slice_sources_changed`, and a change of any of these marks the survey
unsaved. The Slices page reads and writes them: open ui/slices_dock.py
(This grid) and ui/site_scope.py (Whole site) next.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from nsgeo.model import Site
from nsgeo.slices import NORMALISATION_METHODS

from nsgeo_qgis.scene3d_plan import scene_stretch

if TYPE_CHECKING:
    from nsgeo_qgis.session import SiteSession

#: The slice scopes that each keep their own colours (#180).
COLOUR_SCOPES = ("grid", "site", "mag")


def _check_colour_scope(scope: str) -> None:
    if scope not in COLOUR_SCOPES:
        raise ValueError(f"unknown slice scope {scope!r}; expected one of {COLOUR_SCOPES}")


def _merge_resolution(
    old: dict[str, float | str], **fields: float | str | None
) -> dict[str, float | str] | None:
    """`old` with the non-None `fields` laid over it, or None when that
    changes nothing -- the caller's cue not to mark the survey dirty (#71).
    A string (the interpolation method) stays one; a number becomes a float."""
    new = {
        **old,
        **{k: v if isinstance(v, str) else float(v) for k, v in fields.items() if v is not None},
    }
    return None if new == old else new


class SliceChoices:
    """What the Slices page remembers for the open site's grids and Whole site.

    One per session, held as `session.slice_choices`; see the module docstring.
    """

    def __init__(
        self,
        session: SiteSession,
        *,
        require_site: Callable[[], Site],
        mark_dirty: Callable[[], None],
    ) -> None:
        self._session = session
        self._require_site = require_site
        self._mark_dirty = mark_dirty

    # ---- slice sources and the site view ---------------------------------------
    def slice_source(self, grid_id: str) -> dict[str, Any] | None:
        """A copy of the grid's remembered slice source, or None."""
        entry = self._require_site().slice_sources.get(grid_id)
        return None if entry is None else copy.deepcopy(entry)

    def update_source(self, grid_id: str, **changes: Any) -> None:
        sources = self._require_site().slice_sources
        old = sources.get(grid_id)
        new = {**(old or {}), **changes}
        if new == old:
            return
        sources[grid_id] = new
        self._mark_dirty()
        self._session.slice_sources_changed.emit(grid_id)

    def set_slice_preset(self, grid_id: str, name: str | None) -> None:
        """Set only the grid's remembered Slices preset; None removes it (and
        an entry left empty), for undoing an import's first-lines write."""
        if name is not None:
            self.update_source(grid_id, preset=name)
            return
        sources = self._require_site().slice_sources
        old = sources.get(grid_id)
        if old is None or "preset" not in old:
            return
        new = {k: v for k, v in old.items() if k != "preset"}
        if new:
            sources[grid_id] = new
        else:
            del sources[grid_id]
        self._mark_dirty()
        self._session.slice_sources_changed.emit(grid_id)

    def import_preset(self, grid_id: str | None) -> str | None:
        """The preset an import starts on: the grid's remembered choice (None
        stays None), else the site's last, else None. A name that is no longer
        a preset reads as None."""
        site = self._require_site()
        grids = site.import_presets.get("grids", {})
        name = (
            grids[grid_id]
            if grid_id is not None and grid_id in grids
            else (site.import_presets.get("site"))
        )
        return name if name in site.presets else None

    def remember_import_preset(self, grid_id: str | None, name: str | None) -> None:
        """Remember an import's choice for the site and, with a grid, that grid."""
        site = self._require_site()
        before = copy.deepcopy(site.import_presets)
        site.import_presets["site"] = name
        if grid_id is not None:
            site.import_presets.setdefault("grids", {})[grid_id] = name
        if site.import_presets != before:
            self._mark_dirty()

    def import_sets_slice_preset(self, grid_id: str) -> bool:
        """True when an import into this grid would also set its Slices preset:
        the grid has no lines and its remembered slice source has no preset."""
        if self._session.keys_on_grid(grid_id):
            return False
        return "preset" not in (self.slice_source(grid_id) or {})

    def remember_slice_source(
        self, grid_id: str, *, preset: str, lines: tuple[str, ...] | None
    ) -> None:
        """Remember the user's preset and line choice for a grid (`lines=None`
        is "every line"). Keeps an existing gain."""
        self.update_source(grid_id, preset=preset, lines=None if lines is None else list(lines))

    def slice_resolution(self, grid_id: str) -> dict[str, float | str]:
        """A copy of the grid's remembered resolution (#71), or {}."""
        entry = self._require_site().slice_sources.get(grid_id) or {}
        return dict(entry.get("resolution", {}))

    def remember_slice_resolution(
        self,
        grid_id: str,
        *,
        cell: float | None = None,
        dz_ns: float | None = None,
        t0_ns: float | None = None,
        t1_ns: float | None = None,
        method: str | None = None,
        max_distance_spacings: float | None = None,
        smooth_x_m: float | None = None,
        smooth_y_m: float | None = None,
    ) -> None:
        """Merge the given resolution fields into the grid's record (#71);
        None leaves a field as it is. Keeps the preset, lines and gain."""
        merged = _merge_resolution(
            self.slice_resolution(grid_id),
            cell=cell,
            dz_ns=dz_ns,
            t0_ns=t0_ns,
            t1_ns=t1_ns,
            method=method,
            max_distance_spacings=max_distance_spacings,
            smooth_x_m=smooth_x_m,
            smooth_y_m=smooth_y_m,
        )
        if merged is not None:
            self.update_source(grid_id, resolution=merged)

    def restore_slice_resolution(self, grid_id: str, record: dict[str, float | str] | None) -> None:
        """Put the grid's remembered resolution back exactly as `record` (a copy
        taken from `slice_resolution` earlier); None removes it, so a field that
        was only ever seeded is seeded again. For taking an edit back (#193), not
        for choosing. Marks the survey dirty and emits what `remember_slice_resolution`
        does."""
        sources = self._require_site().slice_sources
        entry = dict(sources.get(grid_id) or {})
        if record is None:
            if "resolution" not in entry:
                return
            del entry["resolution"]
        else:
            if entry.get("resolution") == record:
                return
            entry["resolution"] = dict(record)
        if entry:
            sources[grid_id] = entry
        else:
            sources.pop(grid_id, None)
        self._mark_dirty()
        self._session.slice_sources_changed.emit(grid_id)

    def volume_record(self, grid_id: str) -> dict[str, float | str]:
        """A copy of the grid's remembered 3-D settings (M16), or {}."""
        entry = self._require_site().slice_sources.get(grid_id) or {}
        return dict(entry.get("volume", {}))

    def remember_volume(self, grid_id: str, **fields: float | str) -> None:
        """Merge the given 3-D fields into the grid's record. Marks the site dirty only
        when something changed; keeps the preset, lines, gain and resolution."""
        merged = {**self.volume_record(grid_id), **fields}
        self.update_source(grid_id, volume=merged)

    def view_stretch(self, grid_id: str) -> float:
        """The grid's QGIS 3-D view depth stretch: the stored value when it is a finite number
        above 0, else the default. The ParaView export's stretch is separate (`volume_record`)."""
        entry = self._require_site().slice_sources.get(grid_id) or {}
        return scene_stretch(entry.get("view_stretch"))

    def set_view_stretch(self, grid_id: str, value: float) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not (math.isfinite(value) and value > 0)
        ):
            raise ValueError(f"the depth stretch must be a positive number, got {value!r}")
        self.update_source(grid_id, view_stretch=float(value))

    def grid_gain(self, grid_id: str) -> float:
        entry = self._require_site().slice_sources.get(grid_id, {})
        return float(entry.get("gain", 1.0))

    def set_grid_gain(self, grid_id: str, gain: float) -> None:
        if not (math.isfinite(gain) and gain > 0):
            raise ValueError(f"gain must be a positive number, got {gain!r}")
        self.update_source(grid_id, gain=float(gain))

    def site_view(self) -> dict[str, Any]:
        """A copy of the remembered site-view choices."""
        return copy.deepcopy(self._require_site().site_view)

    def set_site_view(
        self,
        *,
        grids: tuple[str, ...] | None = None,
        transform: str | None = None,
        normalisation: str | None = None,
    ) -> None:
        """Merge the given site-view choices; None leaves a field as it is."""
        if normalisation is not None and normalisation not in NORMALISATION_METHODS:
            raise ValueError(
                f"unknown normalisation {normalisation!r}; expected one of {NORMALISATION_METHODS}"
            )
        view = self._require_site().site_view
        new = dict(view)
        if grids is not None:
            new["grids"] = list(grids)
        if transform is not None:
            new["transform"] = transform
        if normalisation is not None:
            new["normalisation"] = normalisation
        if new == view:
            return
        self._require_site().site_view = new
        self._mark_dirty()

    def slice_colours(self, scope: str) -> dict[str, Any]:
        """A copy of a slice scope's remembered colours (#180), or {}.

        `scope` is `"grid"` (This grid) or `"site"` (Whole site). The record is
        `{"own": bool, "style": str}`, each key optional: `own` is True when the
        slice uses the user's own QGIS symbology, `style` that symbology."""
        _check_colour_scope(scope)
        return dict(self._require_site().slice_colours.get(scope, {}))

    def set_slice_colours(
        self, scope: str, *, own: bool | None = None, style: str | None = None
    ) -> None:
        """Merge the given colour choices into a scope's record; None leaves a
        field as it is. Marks the site unsaved only when something changed."""
        _check_colour_scope(scope)
        colours = self._require_site().slice_colours
        old = colours.get(scope, {})
        new = dict(old)
        if own is not None:
            new["own"] = bool(own)
        if style is not None:
            new["style"] = style
        if new == old:
            return
        colours[scope] = new
        self._mark_dirty()

    def site_resolution(self) -> dict[str, float | str]:
        """A copy of Whole site's remembered resolution (#71), or {}."""
        return dict(self._require_site().site_view.get("resolution", {}))

    def remember_site_resolution(
        self,
        *,
        cell: float | None = None,
        dz_ns: float | None = None,
        t0_ns: float | None = None,
        t1_ns: float | None = None,
        method: str | None = None,
        max_distance_spacings: float | None = None,
        smooth_x_m: float | None = None,
        smooth_y_m: float | None = None,
    ) -> None:
        """Merge the given fields into Whole site's remembered resolution
        (#71), apart from every grid's own; None leaves a field as it is."""
        merged = _merge_resolution(
            self.site_resolution(),
            cell=cell,
            dz_ns=dz_ns,
            t0_ns=t0_ns,
            t1_ns=t1_ns,
            method=method,
            max_distance_spacings=max_distance_spacings,
            smooth_x_m=smooth_x_m,
            smooth_y_m=smooth_y_m,
        )
        if merged is None:
            return
        site = self._require_site()
        site.site_view = {**site.site_view, "resolution": merged}
        self._mark_dirty()

    def restore_site_resolution(self, record: dict[str, float | str] | None) -> None:
        """Put Whole site's remembered resolution back exactly as `record`; None
        removes it. As `restore_slice_resolution`, for the site (#193)."""
        site = self._require_site()
        view = dict(site.site_view)
        if record is None:
            if "resolution" not in view:
                return
            del view["resolution"]
        else:
            if view.get("resolution") == record:
                return
            view["resolution"] = dict(record)
        site.site_view = view
        self._mark_dirty()
