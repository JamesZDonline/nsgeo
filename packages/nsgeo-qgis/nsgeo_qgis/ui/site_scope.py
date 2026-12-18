"""The Slices dock's Whole-site scope: what it shows, and the logic behind it.

Spec 4.1-4.5. Two halves:

* Plain functions that read the session and the `SiteEngine` and return
  values -- which grids are in the site, each grid's source, the grid
  list's rows, the seeded resolution, the readout text. No widgets.
* `SiteScope`, the dock's site-scope controller. The two scopes share the
  dock's Position, Resolution and Display widgets (spec 4.1); `SiteScope`
  drives them while the site shows, and the dock delegates to it. It
  declares no signals and computes nothing itself: `SiteEngine` and the
  functions above do. Kept out of `slices_dock.py` so M11's dock grows by
  composition, not by a second copy of its flow.

Every method reached from a Qt signal or timer guards its body, as every
slot in this plugin does (an exception escaping a slot aborts the CI
container). Nothing here prepares This grid's engine (ruling R-P5).

Minimum curvature follows This grid's flow (interpolation spec §7, plan
calls 5 and 7; `refine_flow.RefineFlow`) on the dock's one `refiner`: a
tick that previews a slow grid starts the site's own rest, the rest queues
`SiteEngine.pending_solves` for that tick and then the stretch windows not
solved, and a landed solve redraws through `schedule_refresh()` when the
tick on screen waits for it. A tick by any other method stops the list and
the rest, as before minimum curvature came. Leaving the site stops them too.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
from nsgeo.processing import TIME_BASE_RADAR, time_base_of
from nsgeo.render import DEFAULT_COLORMAP, PercentileClip, UnipolarClip, colormap_names
from nsgeo.slices import (
    SliceWindow,
    ZAxis,
    limit_over_slices,
    plan_windows,
    window_depths_m,
    window_on,
    window_times_ns,
)
from nsgeo.velocity import VelocityModel
from qgis.PyQt.QtCore import QTimer

from nsgeo_qgis.export_task import running_export
from nsgeo_qgis.log import log as _log
from nsgeo_qgis.site_engine import SiteSlice
from nsgeo_qgis.slices_engine import PendingSolve
from nsgeo_qgis.slices_plan import (
    NO_TRANSFORM,
    TIME_BASE_MIXED,
    Resolution,
    SiteSource,
    SliceFinish,
    SourceChoice,
    combined_time_base,
    default_cell,
    mixed_clock_note,
    smallest_safe_cell,
    snap_inside,
    window_levels,
)
from nsgeo_qgis.ui.finish_panel import DISTANCE_TIP
from nsgeo_qgis.ui.refine_flow import RefineFlow
from nsgeo_qgis.ui.site_panel import SiteRow
from nsgeo_qgis.ui.warnings_panel import NOTE, REFUSAL, WARNING, Entry

if TYPE_CHECKING:
    from qgis.PyQt.QtCore import pyqtBoundSignal
    from qgis.PyQt.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QGroupBox,
        QLabel,
        QPushButton,
        QSlider,
    )

    from nsgeo_qgis.refine import Refiner
    from nsgeo_qgis.session import SiteSession
    from nsgeo_qgis.site_engine import SiteEngine
    from nsgeo_qgis.ui.fill_flow import FillFlow
    from nsgeo_qgis.ui.fill_picture import FillPicture
    from nsgeo_qgis.ui.finish_panel import FinishPanel
    from nsgeo_qgis.ui.site_panel import NormalisationPanel, SiteSourcePanel
    from nsgeo_qgis.ui.slices_dock import ElidedLabel
    from nsgeo_qgis.ui.transform_combo import TransformCombo


class SlicesDockView(Protocol):
    """Everything `site_scope` reads or calls on the Slices dock, and nothing else.

    `SlicesDock` satisfies it. The dock owns these widgets, engines and signals; this
    module only reads them, so a rename in the dock is a type error here, not a late
    AttributeError in a slot. The dock is also a `QObject` (`QTimer(dock)` and
    `RefineFlow(dock, ...)` parent to it), which a Protocol cannot say."""

    # The Resolution and Position spins (`dz_spin` is a `QDoubleSpinBox` subclass).
    cell_spin: QDoubleSpinBox
    dz_spin: QDoubleSpinBox
    z0_spin: QDoubleSpinBox
    z1_spin: QDoubleSpinBox
    thickness_spin: QDoubleSpinBox
    step_spin: QDoubleSpinBox
    slice_slider: QSlider
    # Display.
    coverage_check: QCheckBox
    resident_check: QCheckBox
    stretch_combo: QComboBox
    palette_combo: QComboBox
    grid_combo: QComboBox
    transform_combo: TransformCombo
    readout: QLabel
    velocity_label: QLabel
    site_depths_label: QLabel
    status_label: QLabel
    legend_label: ElidedLabel
    export_button: QPushButton
    save_button: QPushButton
    grid_scope_button: QPushButton
    site_scope_button: QPushButton
    source_group: QGroupBox
    # The panels the site wires up, and the state it reads.
    site_panel: SiteSourcePanel
    normalisation_panel: NormalisationPanel
    grid_finish: FinishPanel
    site_finish: FinishPanel
    refiner: Refiner
    #: The fill worker and the flow over it (#193): Whole site's fills run there too.
    fill_worker: Refiner
    fill_flow: FillFlow
    fill_picture: FillPicture
    site_engine: SiteEngine
    session: SiteSession
    # Signals (a bound signal, as read off an instance).
    error: pyqtBoundSignal
    slice_changed: pyqtBoundSignal
    window_changed: pyqtBoundSignal
    window_cleared: pyqtBoundSignal

    def scope(self) -> str: ...

    def show_refine(self) -> None: ...

    def show_warnings(self) -> None: ...

    def own_colours_on(self) -> bool: ...

    @property
    def finish_debounce_ms(self) -> int: ...


@dataclass(frozen=True)
class Spins:
    """The Resolution group's geometry spins, as one scope left them.

    The two scopes share these widgets (spec 4.1) but not their values:
    This grid keeps M11's per-grid seed, the site its own (spec 4.4).
    """

    cell: float
    cell_min: float
    dz_min: float
    dz: float
    z0: float
    z1: float
    time_step: float


def transform_value(text: str) -> str:
    """A transform combo's text as a `SourceChoice.transform`."""
    return NO_TRANSFORM if text in ("", "none") else text


def keys_by_grid(session: Any) -> dict[str | None, tuple[str, ...]]:
    """Every line's key under the grid it is placed on, in survey order.

    One pass over the survey (final review M3). The grid list is refreshed
    on every progress step, so a caller that needs several grids' lines
    builds this once and passes it on, rather than walking every line per
    grid. Unplaced lines are under None.
    """
    out: dict[str | None, list[str]] = {}
    for key in session.keys():  # noqa: SIM118 -- SiteSession.keys(), not a dict
        grid_id = getattr(session.line_for_key(key).placement, "grid_id", None)
        out.setdefault(grid_id, []).append(key)
    return {grid_id: tuple(keys) for grid_id, keys in out.items()}


def grid_keys(
    session: Any, grid_id: str, by_grid: Mapping[str | None, tuple[str, ...]] | None = None
) -> tuple[str, ...]:
    """Every line placed on `grid_id`, in survey order (from `by_grid` when given)."""
    if by_grid is None:
        by_grid = keys_by_grid(session)
    return tuple(by_grid.get(grid_id, ()))


def default_preset(session: Any, grid_id: str) -> str | None:
    """The grid's remembered preset if it still exists, else the first (spec 4.2)."""
    presets = sorted(session.site.presets)
    remembered = (session.slice_choices.slice_source(grid_id) or {}).get("preset")
    if remembered in presets:
        return str(remembered)
    return presets[0] if presets else None


def source_keys(
    session: Any, grid_id: str, by_grid: Mapping[str | None, tuple[str, ...]] | None = None
) -> tuple[str, ...]:
    """The grid's remembered lines, still on it and in survey order; every line
    if none is remembered or they have all left the grid (#74, #100: the reading
    `SlicesDock._read_remembered_lines` gives This grid, so both scopes agree)."""
    every = grid_keys(session, grid_id, by_grid)
    lines = (session.slice_choices.slice_source(grid_id) or {}).get("lines")
    if lines is None:
        return every
    wanted = set(lines)
    kept = tuple(k for k in every if k in wanted)
    return kept if kept else every


def included_grids(
    session: Any, by_grid: Mapping[str | None, tuple[str, ...]] | None = None
) -> tuple[str, ...]:
    """The remembered included grids, in site order; every grid with lines if none."""
    ids = [grid.id for grid in session.gpr_grids()]
    stored = session.slice_choices.site_view().get("grids")
    if stored is None:
        wanted = set(by_grid if by_grid is not None else keys_by_grid(session))
    else:
        wanted = set(stored)
    return tuple(g for g in ids if g in wanted)


def stored_transform(session: Any, offered: Iterable[str], fallback: str) -> str:
    """The remembered transform, or `fallback` when none is stored or it is not
    offered any more (ruling T2-c: `set_site_view` does not validate it)."""
    stored = session.slice_choices.site_view().get("transform")
    return stored if stored in set(offered) else fallback


def stored_method(session: Any) -> str:
    """The remembered normalisation; "none" when absent (spec 4.6: off by default)."""
    return str(session.slice_choices.site_view().get("normalisation") or "none")


def site_source(session: Any, included: Iterable[str], transform_text: str) -> SiteSource:
    """Each included grid's own preset and lines, under the site's one transform."""
    transform = transform_value(transform_text)
    by_grid = keys_by_grid(session)
    grids = []
    for grid_id in included:
        preset = default_preset(session, grid_id)
        if preset is None:
            continue  # no preset in the survey: nothing can be prepared
        grids.append(
            SourceChoice(
                grid_id=grid_id,
                preset=preset,
                transform=transform,
                line_keys=source_keys(session, grid_id, by_grid),
            )
        )
    return SiteSource(transform=transform, grids=tuple(grids))


def grid_time_bases(session: Any, source: SiteSource, site_engine: Any) -> dict[str, str]:
    """Each grid's clock, as the picture and the export have it (#97, ruling R15).

    A ready grid is read from the steps its preparation captured
    (`prepared_steps`), which a later save over the preset does not
    change. A grid still queued or preparing has no cubes yet, so its live
    preset stands in. A grid with no lines or a failed preparation is not
    drawn or exported, so it is left out.
    """
    out: dict[str, str] = {}
    for choice in source.grids:
        state = state_text(site_engine, choice.grid_id)
        engine = site_engine.engine_for(choice.grid_id)
        if state == "ready" and engine is not None:
            steps: Any = engine.prepared_steps
        elif state in ("queued", "waiting") or state.startswith("preparing"):
            steps = session.site.presets.get(choice.preset, [])
        else:
            continue
        out[choice.grid_id] = time_base_of(steps)
    return out


#: The Export button's tooltip while an export runs (`offer_export`).
EXPORT_RUNNING_TIP = "An export is running: wait for it to finish, or cancel it in the task list."


def offer_export(button: Any, ready: bool) -> None:
    """Enable the Export button when the scope is `ready` and no export runs, so it
    offers only what a click would open (walkthrough, #193: it stayed enabled while
    an export ran and a click answered with a message). While one runs it says why;
    the plugin re-reads this when an export starts and when it ends."""
    running = running_export() is not None
    button.setEnabled(ready and not running)
    button.setToolTip(EXPORT_RUNNING_TIP if running else "")


def state_text(site_engine: Any, grid_id: str) -> str:
    """Spec 4.2's state column: ready / preparing n of m / no lines / ..."""
    try:
        state = site_engine.grid_state(grid_id)
    except KeyError:
        return "waiting"
    if state == "preparing":
        progress = site_engine.grid_progress(grid_id)
        if progress is not None:
            return f"preparing {progress[0]} of {progress[1]}"
    return str(state)


def site_rows(
    session: Any,
    site_engine: Any,
    included: Iterable[str],
    by_grid: Mapping[str | None, tuple[str, ...]] | None = None,
) -> list[SiteRow]:
    """One row per grid in the site, in site order; one pass over the lines (M3)."""
    if by_grid is None:
        by_grid = keys_by_grid(session)
    chosen = set(included)
    rows = []
    for grid in session.gpr_grids():
        every = grid_keys(session, grid.id, by_grid)
        keys = source_keys(session, grid.id, by_grid)
        if not every:
            state = "no lines"
        elif grid.id not in chosen:
            state = "not included"
        else:
            state = state_text(site_engine, grid.id)
        rows.append(
            SiteRow(
                grid_id=grid.id,
                preset=default_preset(session, grid.id) or "",
                lines=f"{len(keys)} / {len(every)}",
                state=state,
                included=grid.id in chosen,
            )
        )
    return rows


def left_out_states(site_engine: Any, included: Iterable[str]) -> dict[str, str]:
    """Included grids that are in no site file, grid id to `grid_state`:
    failed, or no lines (ruling T4-a). What the file records (Ruling F-2)."""
    out = {}
    for grid_id in included:
        state = state_text(site_engine, grid_id)
        if state == "no lines" or state.startswith("failed"):
            out[grid_id] = state
    return out


def left_out(site_engine: Any, included: Iterable[str]) -> list[str]:
    """`left_out_states` as the export message names them: `C (no lines)`."""
    return [f"{g} ({state})" for g, state in left_out_states(site_engine, included).items()]


def busy(site_engine: Any, included: Iterable[str]) -> bool:
    """Whether any included grid is still queued or preparing (ruling T4-a)."""
    return any(
        state_text(site_engine, g) in ("queued", "waiting")
        or state_text(site_engine, g).startswith("preparing")
        for g in included
    )


def seed_cell(session: Any, included: Iterable[str]) -> tuple[float, float] | None:
    """`(floor, cell)`: `default_cell` for the finest-spaced included grid (spec 4.4).

    The floor is the largest of the grids' `smallest_safe_cell`, so no grid's
    own frame can be made undrawable from the arrows (walkthrough W7). The
    lattice over all of them can be larger than is drawn at this cell; the
    engine then draws a coarser preview and says so (`SiteEngine.preview_note`).
    """
    grids = [session.grid(g) for g in included]
    if not grids:
        return None
    floor = max(0.01, *(smallest_safe_cell(g.size_x, g.size_y) for g in grids))
    finest = min(g.default_spacing for g in grids)
    return floor, default_cell(finest, floor)


def first_headers(session: Any, grids: Iterable[str]) -> list[Any]:
    """Each grid's first source line's header, for the grids that have a line."""
    headers = []
    by_grid = keys_by_grid(session)
    for grid_id in grids:
        keys = source_keys(session, grid_id, by_grid)
        if keys:
            headers.append(session.line_for_key(keys[0]).header)
    return headers


def header_z_seed(session: Any, included: Iterable[str]) -> tuple[float, float] | None:
    """`(z0, z1)` from the included grids' first lines' headers, before any is prepared.

    The union of what the headers record; replaced by the prepared bounds
    once a grid is ready (`ready_z_bounds`), as M11 corrects its own
    header-seeded range once its lines are prepared.
    """
    headers = first_headers(session, included)
    if not headers:
        return None
    lo = min(h.position_ns for h in headers)
    hi = max(h.position_ns + (h.n_samples - 1) * h.dt_ns for h in headers)
    return lo, hi


def ready_z_bounds(site_engine: Any) -> tuple[float, float] | None:
    """The union of the ready grids' prepared time bounds (spec 4.3 and 4.4)."""
    spans = []
    for grid_id in site_engine.ready_grids:
        engine = site_engine.engine_for(grid_id)
        bounds = engine.prepared_z_bounds() if engine is not None else None
        if bounds is not None:
            spans.append(bounds)
    if not spans:
        return None
    return min(s[0] for s in spans), max(s[1] for s in spans)


def levels(z: ZAxis, thickness_ns: float, step_ns: float) -> tuple[int, int]:
    """`(thickness_levels, step_levels)` on `z`, rounded as M11 rounds them."""
    return window_levels(thickness_ns, step_ns, z.dz_ns)


def readout(z: ZAxis, window: SliceWindow, thickness_levels: int, step_levels: int) -> str:
    """`slice i / N · lo–hi ns`, from the site window actually used (trap 5)."""
    windows = plan_windows(z, thickness_levels, step_levels)
    index = min(len(windows) - 1, window.k0 // step_levels)
    lo, hi = window_times_ns(z, window)
    return f"slice {index + 1} / {len(windows)} · {lo:.1f}–{hi:.1f} ns"


def grid_velocity(session: Any, engine: Any) -> VelocityModel | None:
    """A grid's depth velocity: the one rule cuts and slices share
    (`SiteSession.grid_depth_velocity`), never a line's override."""
    if engine is None:
        return None
    try:
        choice = engine.choice
        if choice is None:
            return None
        return session.grid_depth_velocity(choice.grid_id)
    except (RuntimeError, KeyError):
        return None


def site_velocities(session: Any, site_engine: Any) -> dict[str, VelocityModel | None]:
    """Each ready grid's resolved velocity, for the readout and the export."""
    return {g: grid_velocity(session, site_engine.engine_for(g)) for g in site_engine.ready_grids}


def depths_text(
    site_engine: Any,
    windows: Mapping[str, SliceWindow | None],
    velocities: Mapping[str, VelocityModel | None],
) -> str:
    """`A 0.60–0.80 m · B 0.52–0.70 m · C no data` (spec 4.3).

    From each grid's own window on its own axis (trap 5), through its own
    velocity; a grid whose range misses the window is named, not dropped.
    """
    parts = []
    for grid_id, window in windows.items():
        engine = site_engine.engine_for(grid_id)
        z = engine.z if engine is not None else None
        velocity = velocities.get(grid_id)
        if window is None or z is None:
            parts.append(f"{grid_id} no data")
        elif velocity is None:
            parts.append(f"{grid_id} no velocity")
        else:
            lo, hi = window_depths_m(z, window, velocity)
            parts.append(f"{grid_id} {lo:.2f}–{hi:.2f} m")
    return " · ".join(parts)


def max_distance_tooltip(session: Any, included: Iterable[str], spacings: float) -> str:
    """The Max distance control's tooltip, with each included grid's metres
    (interpolation spec §8): the one value is a multiple of every grid's own
    line spacing, so grids with different spacings are treated alike."""
    metres = [f"{g} {spacings * session.grid(g).default_spacing:.2f} m" for g in included]
    text = (
        DISTANCE_TIP + " (in each grid's own line spacings, so grids with different spacings "
        "are treated alike)"
    )
    return text + ("\n" + " · ".join(metres) if metres else "")


# ---- the widgets the two scopes share ----------------------------------------------


def show_scope_widgets(dock: SlicesDockView) -> None:
    """Show the dock's scope: Whole site swaps Source for the grid list and
    adds Normalisation (spec 4.1); Position, Resolution and Display stay."""
    site = dock.scope() == "site"
    dock.grid_scope_button.setChecked(not site)
    dock.site_scope_button.setChecked(site)
    dock.source_group.setVisible(not site)
    dock.site_panel.setVisible(site)
    dock.normalisation_panel.setVisible(site)
    dock.velocity_label.setVisible(not site)
    dock.site_depths_label.setVisible(site)
    dock.grid_finish.setVisible(not site)
    dock.site_finish.setVisible(site)
    # Residency stays per grid and automatic in the site (spec 4.8).
    dock.resident_check.setVisible(not site)
    dock.save_button.setVisible(not site)
    dock.export_button.setText("Export site GeoTIFF…" if site else "Export GeoTIFF…")
    # Spec 4.5: the first stretch names what it is shared across; its index
    # meaning is unchanged. Blocked: renaming the current item emits
    # currentTextChanged.
    dock.stretch_combo.blockSignals(True)
    try:
        dock.stretch_combo.setItemText(
            0, "shared across the site" if site else "shared across the cube"
        )
    finally:
        dock.stretch_combo.blockSignals(False)


def capture_spins(dock: SlicesDockView) -> Spins:
    return Spins(
        cell=dock.cell_spin.value(),
        cell_min=dock.cell_spin.minimum(),
        dz_min=dock.dz_spin.minimum(),
        dz=dock.dz_spin.value(),
        z0=dock.z0_spin.value(),
        z1=dock.z1_spin.value(),
        time_step=dock.dz_spin.singleStep(),
    )


def set_spins_quietly(dock: SlicesDockView, **values: float) -> bool:
    """Set Resolution spins with their signals blocked (a seed or a restore,
    never the user's change); whether any moved."""
    spins = {"cell": dock.cell_spin, "dz": dock.dz_spin, "z0": dock.z0_spin}
    spins["z1"] = dock.z1_spin
    changed = False
    for name, value in values.items():
        spin = spins[name]
        before = spin.value()
        if value == before:
            continue
        if spin.hasFocus() and spin.cleanText() != spin.textFromValue(before):
            continue  # half-typed: the user's text is not ours to overwrite
        spin.blockSignals(True)
        try:
            spin.setValue(value)
        finally:
            spin.blockSignals(False)
        changed = changed or spin.value() != before
    return changed


def restore_spins(dock: SlicesDockView, spins: Spins) -> None:
    set_dz_floor(dock, spins.dz_min)
    set_cell_floor(dock, spins.cell_min)
    for spin in (dock.dz_spin, dock.z0_spin, dock.z1_spin):
        spin.setSingleStep(spins.time_step)
    set_spins_quietly(dock, cell=spins.cell, dz=spins.dz, z0=spins.z0, z1=spins.z1)


def set_cell_floor(dock: SlicesDockView, floor: float) -> None:
    dock.cell_spin.blockSignals(True)
    try:
        dock.cell_spin.setMinimum(floor)
    finally:
        dock.cell_spin.blockSignals(False)


def set_dz_floor(dock: SlicesDockView, floor: float) -> None:
    """Raise `dz_spin`'s minimum to the sample interval (#177). The box only: a
    remembered resolution or a cube record is never changed.

    `setMinimum` re-renders the box's text only when it clamps the value, which
    would lose a half-typed value (#105); it is called only when the floor
    differs, so a tick that changes nothing never reaches it."""
    spin = dock.dz_spin
    if spin.minimum() == round(floor, spin.decimals()):
        return
    spin.blockSignals(True)
    try:
        spin.setMinimum(floor)
    finally:
        spin.blockSignals(False)


def site_dt_floor(session: Any, included: Iterable[str]) -> float | None:
    """The finest sample interval among each included grid's first line, or None."""
    dts = [float(h.dt_ns) for h in first_headers(session, included)]
    return min(dts) if dts else None


#: The owner Whole site's picture and latch are kept under (`FillPicture`): a
#: tuple, so no grid id can equal it.
SITE_OWNER = ("site",)


def values_scale(key: tuple[Any, ...]) -> tuple[Any, ...]:
    """What in the site's stretch key (`SiteScope.stretch_key`) sets the values'
    scale: the thickness, the source, the normalisation and gains, the finish, the
    polarity, and each grid's placement and line spacing (`values_key`: the
    spacing sets the reach in metres, as This grid's finish in metres does, and
    the placement the seams the normalisation reads). Not the cell, nor which
    grids are ready: those lay the same values out again (#236)."""
    thickness, source, _cell, _ready, method, gains, finish, unipolar, placed = key
    return (thickness, source, method, gains, finish, unipolar, placed)


class SiteScope:
    """The dock's Whole-site half: its state, and what its widgets do in it.

    Built by `SlicesDock`, which owns the widgets, the `SiteEngine` and the
    scope switch, and delegates to this. `dock.site_panel`,
    `dock.normalisation_panel` and `dock.site_finish` are wired here.
    """

    def __init__(self, dock: SlicesDockView) -> None:
        self.dock = dock
        #: The site slice last drawn, and its window on the site axis.
        self.slice: SiteSlice | None = None
        self.window: SliceWindow | None = None
        #: The site axis the slider was last ranged over, and the top time
        #: carried across a scope switch until an axis exists to put it on
        #: (spec 4.1: switching keeps the window's time).
        self.z_shown: ZAxis | None = None
        self.pending_top: float | None = None
        self.source_sent: SiteSource | None = None
        self.res_applied: Resolution | None = None
        #: Why the last resolution was refused (None when it was applied).
        self.problem: str | None = None
        #: Whether the last tick drew the site (the Warnings section reads it).
        self.drawn = False
        #: The ready grids the last tick was set up for.
        self.ready_handled: tuple[str, ...] | None = None
        #: `(top_ns, thickness_ns)` of the last tick, as `slice_at` took them:
        #: the window its rest solves, never one re-derived from the spins.
        self.drawn_at: tuple[float, float] | None = None
        #: The included set the cell was last seeded for (spec 4.4: only when
        #: it changes). Which of dz/z0/z1 are the user's is no flag here: it
        #: is read off the remembered record each time (`seed_z`, #71).
        self.cell_seeded_for: tuple[str, ...] | None = None
        #: The site's Resolution values when the dock last left it.
        self.spins: Spins | None = None
        #: The limit the map layer has now (the last one `display_limit` gave),
        #: kept until the stretch for the new picture lands (#193), and the
        #: scale of the values it was measured over (`values_scale`, #236).
        self.limit_shown: float | None = None
        self.limit_shown_scale: tuple[Any, ...] | None = None
        #: The stretch key a rescaled draw waits for, the picture kept on the
        #: map meanwhile (`waits_for_stretch`, #236), or None.
        self.stretch_awaited: tuple[Any, ...] | None = None
        #: Set for the one draw on the slice's own limit after the stretch it
        #: waited for failed or was cancelled: it asks for no stretch.
        self.without_stretch = False
        #: Ruling T3-g: at most one tick per event-loop pass, latest values.
        self.tick = QTimer(dock)
        self.tick.setSingleShot(True)
        self.tick.setInterval(0)
        self.tick.timeout.connect(self._run_tick)
        #: An Interpolation edit's redraw waits out This grid's pause
        #: (the dock's `finish_debounce_ms`): it re-plans every grid's weights and
        #: re-measures the shared stretch, so a keystroke or a held arrow must
        #: not pay that once a step. 0.2.0's site radius went through
        #: the dock's own debounce, the same 120 ms.
        self.finish_debounce = QTimer(dock)
        self.finish_debounce.setSingleShot(True)
        self.finish_debounce.setInterval(dock.finish_debounce_ms)
        self.finish_debounce.timeout.connect(self._on_finish_timeout)
        #: The site's side of the dock's refiner (plan calls 5 and 7): its
        #: rest, its preview, the running list's progress, and the shared
        #: stretch, `(key, limit, final)` keyed by `stretch_key`.
        self.refine = RefineFlow(dock, dock.refiner, self._on_rest)

        dock.site_panel.included_changed.connect(self._on_included_changed)
        dock.site_panel.transform_changed.connect(self._on_transform_changed)
        dock.site_panel.selected_changed.connect(self._on_selected_changed)
        dock.normalisation_panel.method_changed.connect(self._on_method_changed)
        dock.normalisation_panel.gain_changed.connect(self._on_gain_changed)
        dock.site_finish.edited.connect(self._on_finish_edited)

    @property
    def session(self) -> Any:
        return self.dock.session

    @property
    def engine(self) -> Any:
        return self.dock.site_engine

    @property
    def showing(self) -> bool:
        return self.dock.scope() == "site"

    @property
    def provisional(self) -> bool:
        """Whether the site tick on screen previews a grid, refined once the
        depth rests (plan call 5)."""
        return self.refine.provisional

    def included(self) -> tuple[str, ...]:
        return included_grids(self.session) if self.session.is_open else ()

    # ---- entering and leaving ---------------------------------------------
    def enter(self, top: float | None) -> None:
        """The dock has switched to the site: restore its view and start it."""
        dock = self.dock
        self.pending_top = top
        self.z_shown = None
        self.ready_handled = None
        self.drop_stretch()
        self.limit_shown = None
        panel = dock.site_panel
        panel.set_transform(
            stored_transform(
                self.session, panel.transform_combo.values(), dock.transform_combo.value()
            )
        )
        dock.normalisation_panel.set_method(stored_method(self.session))
        # #71: the finish the user chose for the site, before the rows'
        # tooltip turns the max distance into metres. Quietly: a restore never
        # writes (interpolation spec §8).
        dock.site_finish.set_value(
            SliceFinish().updated(self.session.slice_choices.site_resolution())
        )
        self.refresh_rows()
        if panel.selected_grid() is None:
            panel.select_grid(dock.grid_combo.currentText() or None)
        self._on_selected_changed(panel.selected_grid() or "")
        included = self.included()
        if self.spins is not None and included == self.cell_seeded_for:
            restore_spins(dock, self.spins)
        else:
            self.seed_resolution(included)
        self.refill_palette()
        self.send_source(force=True)
        self.apply_resolution()

    def leave(self) -> None:
        """The dock is leaving the site: keep its values, stop it (Ruling 1).

        Called after the dock's scope reads "grid": `cancel()` waits, bounded,
        in a nested event loop, and a tick firing inside it must find the
        site gone.
        """
        self.spins = capture_spins(self.dock)
        self.tick.stop()
        self.finish_debounce.stop()
        # The two scopes share the refiner: the site's list must not run on
        # under This grid, nor its rest fire there.
        self.refine.stop()
        self.stop_fill_work()
        self.engine.cancel()
        self.slice = None
        self.window = None
        self.drawn_at = None
        self.limit_shown = None

    def stop_fill_work(self) -> None:
        """The site's fills and stretch run on no longer (#193): the flow is
        shared with This grid, so only the scope that owns it stops it. Its
        latch and note go with it (a new request, in a later visit)."""
        self.dock.fill_flow.stop()
        self.dock.fill_picture.unlatch()

    def drop_stretch(self) -> None:
        """The held shared stretch is no longer for these grids or this
        resolution: drop it, and cancel one measured over what it snapshotted."""
        self.refine.stretch = None
        self.dock.fill_flow.drop_stretch()

    def forget(self) -> None:
        """A different survey: nothing the last one's site view held applies,
        the interpolation settings included (#71: a second survey inherited the first's)."""
        self.spins = None
        self.cell_seeded_for = None
        self.source_sent = None
        self.res_applied = None
        self.problem = None
        self.refine.stretch = None
        self.limit_shown = None
        self.dock.site_finish.set_value(SliceFinish())

    def shown_top(self) -> float | None:
        z = self.z_shown
        if z is None:
            return self.pending_top
        return z.t0_ns + self.dock.slice_slider.value() * z.dz_ns

    # ---- source --------------------------------------------------------------
    def transform(self) -> str:
        return transform_value(self.dock.site_panel.transform())

    def source(self) -> SiteSource | None:
        """Every included grid, each with its own remembered (or first) preset
        and lines, under the site's one transform (spec 4.2)."""
        if not self.session.is_open:
            return None
        return site_source(self.session, self.included(), self.dock.site_panel.transform())

    def send_source(self, *, force: bool = False) -> None:
        """Hand the site its source when it changed, or always (`force`: the
        site resumes after `cancel()` only through `set_source`)."""
        source = self.source()
        if source is None or (not force and source == self.source_sent):
            return
        try:
            self.source_sent = source
            self.refine.stretch = None
            self.engine.set_source(source)
        except Exception as exc:  # noqa: BLE001 -- reported, never raised past a slot
            self.dock.error.emit(f"could not prepare the site: {exc}")
        self.refresh_rows()

    def gains(self) -> dict[str, float]:
        """Each included grid's manual gain (spec 4.6), from the survey."""
        return {g: self.session.slice_choices.grid_gain(g) for g in self.included()}

    def velocities(self) -> dict[str, VelocityModel | None]:
        return site_velocities(self.session, self.engine)

    def left_out(self) -> list[str]:
        return left_out(self.engine, self.included())

    def left_out_states(self) -> dict[str, str]:
        return left_out_states(self.engine, self.included())

    def set_lines(self, grid_id: str, keys: tuple[str, ...]) -> None:
        """A line choice for one grid: its remembered source; only it re-prepares.
        Every line ticked is every line, now and later (#101, the user's
        ruling): remembered as `lines=None`, as This grid's `set_included` does."""
        preset = default_preset(self.session, grid_id)
        if preset is None:
            raise ValueError("the survey has no preset to prepare the grid with")
        every = set(grid_keys(self.session, grid_id))
        lines = None if set(keys) == every else tuple(keys)
        self.session.slice_choices.remember_slice_source(grid_id, preset=preset, lines=lines)
        self.send_source()

    def on_session_changed(self) -> None:
        """A session signal while the site shows (from `rebuild_source`).

        The cached stretch is not dropped here (final review I2): its key
        holds everything a session edit can change in the values drawn
        (`display_limit`), so a velocity edit, which only relabels depths,
        keeps it, and a spacing edit or a move does not.
        """
        self.send_source()
        self.refresh_rows()
        self.update_export_button()
        self.schedule_refresh()

    # ---- the grid list and normalisation ----------------------------------------
    def refresh_rows(self) -> None:
        """The grid list and the max distance tooltip, from one pass over the lines (M3)."""
        dock = self.dock
        if not self.session.is_open:
            dock.site_panel.set_rows([])
            return
        by_grid = keys_by_grid(self.session)
        included = included_grids(self.session, by_grid)
        dock.site_panel.set_rows(site_rows(self.session, self.engine, included, by_grid))
        dock.site_finish.max_distance_spin.setToolTip(
            max_distance_tooltip(self.session, included, dock.site_finish.max_distance_spin.value())
        )

    def export_busy(self) -> bool:
        """Ruling T4-a: an included grid is queued or preparing. The button and the
        export's own refusal both ask this, so they never disagree: a grid left out
        whose cancelled read still runs does not hold the export back."""
        return busy(self.engine, self.included())

    def update_export_button(self) -> None:
        """Ruling T4-a: no export while an included grid is queued or preparing,
        nor while an export runs (`offer_export`)."""
        ready = bool(self.engine.ready_grids) and self.engine.lattice is not None
        offer_export(self.dock.export_button, ready and not self.export_busy())

    def on_changed(self) -> None:
        """`SiteEngine.on_changed`, kept cheap: the rows, the export button, and
        a tick when the ready grids changed. It may run between the site's
        gate and its dispatch, so it never prepares This grid (R-P5)."""
        try:
            if not self.showing or not self.session.is_open:
                return
            self.refresh_rows()
            self.update_export_button()
            if self.engine.ready_grids != self.ready_handled:
                self.schedule_refresh()
        except Exception as exc:  # noqa: BLE001 -- reached from task callbacks
            _log(f"could not update the site list: {exc}")

    def _on_included_changed(self, grid_ids: Iterable[str]) -> None:
        # `SiteSourcePanel.included_changed` is `pyqtSignal(object)`: the ids, a tuple.
        try:
            included = tuple(grid_ids)
            if included == self.included():
                return
            self.session.slice_choices.set_site_view(grids=included)
            if included != self.cell_seeded_for:
                self.seed_resolution(included)
            self.send_source()
            self.apply_resolution()
        except Exception as exc:  # noqa: BLE001 -- a slot on a panel signal
            self.dock.error.emit(f"could not change the site's grids: {exc}")

    def _on_transform_changed(self, text: str) -> None:
        try:
            self.session.slice_choices.set_site_view(transform=text)
            self.refill_palette()
            self.send_source()
            self.schedule_refresh()
        except Exception as exc:  # noqa: BLE001 -- a slot on a panel signal
            self.dock.error.emit(f"could not change the site's transform: {exc}")

    def _on_selected_changed(self, grid_id: str) -> None:
        try:
            gain = (
                self.session.slice_choices.grid_gain(grid_id)
                if grid_id and self.session.is_open
                else 1.0
            )
            self.dock.normalisation_panel.set_grid(grid_id or None, gain)
        except Exception as exc:  # noqa: BLE001 -- a slot on a panel signal
            _log(f"could not follow the selected grid: {exc}")

    def _on_method_changed(self, method: str) -> None:
        try:
            self.session.slice_choices.set_site_view(normalisation=method)
            self.schedule_refresh()
        except Exception as exc:  # noqa: BLE001 -- a slot on a panel signal
            self.dock.error.emit(f"could not change the normalisation: {exc}")

    def _on_gain_changed(self, grid_id: str, gain: float) -> None:
        try:
            self.session.slice_choices.set_grid_gain(grid_id, gain)
            self.schedule_refresh()
        except Exception as exc:  # noqa: BLE001 -- a slot on a panel signal
            self.dock.error.emit(f"could not change grid {grid_id!r}'s gain: {exc}")

    def _on_finish_edited(self, field: str, value: float | str) -> None:
        """The site's Interpolation panel was edited by hand: remember it for
        the site (#71) and refresh the tooltip's metres at once, as This grid
        remembers and relabels at once, then redraw after the pause
        (`finish_debounce`). A seed or restore never gets here
        (`FinishPanel.set_value` announces nothing). Guarded: a raising
        receiver of `FinishPanel.edited` is reported by PyQt's unraisable
        hook, not by the panel's own guard."""
        try:
            if self.showing and self.session.is_open:
                if field in ("method", "max_distance_spacings"):
                    self.dock.fill_picture.unlatch()
                self.session.slice_choices.remember_site_resolution(**{field: value})
                self.refresh_rows()
                self.finish_debounce.start()
        except Exception as exc:  # noqa: BLE001 -- a slot on `FinishPanel.edited`
            _log(f"could not follow the interpolation setting: {exc}")

    def _on_finish_timeout(self) -> None:
        try:
            self.schedule_refresh()
        except Exception as exc:  # noqa: BLE001 -- a QTimer.timeout slot
            _log(f"could not redraw after an interpolation edit: {exc}")

    # ---- resolution ---------------------------------------------------------------
    def seed_resolution(self, included: tuple[str, ...]) -> None:
        """Spec 4.4: the cell by M11's rule for the finest-spaced included grid,
        then dz/z0/z1 by `seed_z`, from the included grids' headers until one
        is ready.

        A cell the user chose for the site (#71) is laid over the cell seed,
        quietly, as This grid lays a grid's own over its seed; the floor just
        raised clamps it. A remembered cell leaves the z range seeded.
        """
        dock = self.dock
        is_open = self.session.is_open
        seed = seed_cell(self.session, included) if is_open else None
        if seed is not None:
            floor, cell = seed
            set_cell_floor(dock, floor)
            set_spins_quietly(dock, cell=cell)
        remembered = self.session.slice_choices.site_resolution() if is_open else {}
        if "cell" in remembered:
            set_spins_quietly(dock, cell=remembered["cell"])
        self.cell_seeded_for = included
        self.seed_z(included)

    def seed_z(self, included: tuple[str, ...] | None = None) -> bool:
        """dz/z0/z1, field by field (#71, Ruling 14), on every seed and every
        change to the ready grids. Whether any spin moved.

        The bounds are the union of the ready grids' prepared bounds (spec
        4.3), snapped inside them. Before any grid is ready they are the
        headers of `included`, which only `seed_resolution` passes: a tick
        with nothing ready leaves the spins alone.

        A field the user chose -- a hand edit is remembered at once, through
        `SlicesDock._on_resolution_edited` -- is read from the record, never
        from its spin: dz as remembered, and z0/z1 clamped into the bounds as
        M11's `_clamp_z_to_prepared` clamps. So a range clamped while only one
        short grid was ready widens again as the others become ready. A field
        never chosen takes the data's own value: the sample interval, or the
        bounds. Each on its own, so a remembered dz does not hold z0/z1.

        As in M11 (Review Focus 1), a range the clamp would leave empty
        (z1 <= z0), such as a remembered one wholly past the data, takes the
        bounds at both ends. The record is never written here: it stands, for
        a later crop that frees the range, until the user edits the other end
        against the range shown (Ruling 15, `SlicesDock._edited_fields`)."""
        dock = self.dock
        if not self.session.is_open:
            return False
        bounds = ready_z_bounds(self.engine)
        if bounds is not None:
            low = snap_inside(bounds[0], dock.z0_spin.decimals(), upper=False)
            high = snap_inside(bounds[1], dock.z1_spin.decimals(), upper=True)
        else:
            header = header_z_seed(self.session, included) if included else None
            if header is None:
                return False
            low, high = header
        # The default dz is the coarsest included interval from the headers
        # at all times, ready or not (prepared dt equals the header's), so it
        # does not flip as the grids become ready (#177).
        dts = [h.dt_ns for h in first_headers(self.session, included or self.included())]
        dt = max(dts) if dts else None
        floor = site_dt_floor(self.session, included if included else self.included())
        if floor is not None:
            set_dz_floor(dock, floor)
        remembered = self.session.slice_choices.site_resolution()
        z0 = max(remembered["t0_ns"], low) if "t0_ns" in remembered else low
        z1 = min(remembered["t1_ns"], high) if "t1_ns" in remembered else high
        if z1 <= z0:
            z0, z1 = low, high
        values = {"z0": z0, "z1": z1}
        step = floor if floor is not None else dt
        if step is not None:
            # One finest sample per arrow click, whatever dz the user chose.
            for spin in (dock.dz_spin, dock.z0_spin, dock.z1_spin):
                # A set re-renders the box's text, losing a half-typed value (#105).
                if spin.singleStep() != step:
                    spin.setSingleStep(step)
        if "dz_ns" in remembered:
            values["dz"] = remembered["dz_ns"]
        elif dt is not None:
            values["dz"] = dt
        return bool(set_spins_quietly(dock, **values))

    def apply_resolution(self, *, refresh: bool = True) -> None:
        """The Resolution spins to the site, then the slider and a tick. An
        unchanged resolution is not re-sent: it would drop every gather."""
        dock = self.dock
        try:
            resolution = Resolution(
                cell=dock.cell_spin.value(),
                dz_ns=dock.dz_spin.value(),
                t0_ns=dock.z0_spin.value(),
                t1_ns=dock.z1_spin.value(),
            )
        except ValueError as exc:
            dock.error.emit(str(exc))
            return
        try:
            if resolution != self.res_applied:
                self.res_applied = None
                self.drop_stretch()
                self.engine.set_resolution(resolution)
                self.res_applied = resolution
            self.problem = None
        except Exception as exc:  # noqa: BLE001 -- e.g. a resolution or transform the engine
            # refuses; a size never is one (a big site is drawn as a preview). The
            # reason stands in the Warnings section, so it is not also a toast.
            self.problem = str(exc)
        try:
            self.sync_slider()
            if refresh:
                self.schedule_refresh()
        except Exception as exc:  # noqa: BLE001 -- reached from slots
            _log(f"could not follow the site's resolution: {exc}")

    def sync_slider(self) -> None:
        """Range the slider over the site axis, keeping the top time shown."""
        slider = self.dock.slice_slider
        z = self.engine.site_z
        top = self.shown_top()
        slider.blockSignals(True)
        try:
            if z is None:
                slider.setRange(0, 0)
                self.pending_top = top
            else:
                slider.setRange(0, max(0, z.nz - 1))
                if top is not None:
                    nearest = int(round((top - z.t0_ns) / z.dz_ns))
                    slider.setValue(max(0, min(z.nz - 1, nearest)))
                self.pending_top = None
        finally:
            slider.blockSignals(False)
        self.z_shown = z

    # ---- the tick -------------------------------------------------------------------
    def schedule_refresh(self) -> None:
        """Ruling T3-g: one tick per event-loop pass, always with the latest values."""
        if self.showing and not self.tick.isActive():
            self.tick.start()

    def _run_tick(self) -> None:
        try:
            if not self.showing:
                return
            ready = self.engine.ready_grids
            if ready != self.ready_handled:
                # Grids became ready, or left: the axis may have changed, so
                # the stretch is measured afresh. A running list was queued
                # for the old grids and axis: cancelled here, since the tick
                # below may be a full draw, which leaves a list alone (final
                # review M-5).
                self.ready_handled = ready
                self.drop_stretch()
                self.refine.cancel()
                if self.seed_z():
                    self.apply_resolution(refresh=False)
                self.sync_slider()
                self.update_export_button()
            # The wait cursor is the tick's own: only it knows which grids it
            # finishes, and so whether it builds anything (`refresh_slice`).
            self.refresh_slice()
        except Exception as exc:  # noqa: BLE001 -- a QTimer slot
            _log(f"could not redraw the site: {exc}")

    def refresh_slice(self) -> None:
        """One tick, now: every ready grid at the slider's window.

        With minimum curvature a grid whose solve is slow is drawn as its
        kriging preview, and the flow decides the rest and the worker from
        what the tick previewed (`RefineFlow.previewed`): a preview of a new
        window cancels a running list, a landed grid's redraw while the
        others still solve does not. A full minimum-curvature tick leaves a
        running list alone; any other method's stops it (plan call 5).

        Which grids the tick previews is known only once it has drawn them.
        Whether it must build weights or plans is known before: from the grids
        present at its window alone (`SiteEngine.fills_missing`). Those are worked
        out on the fill worker (#193), after cancelling a running list so the old
        list neither competes with the builds nor keeps the plans they drop
        alive (`RefineFlow.before_draw`), and the tick draws once they have
        landed; the map keeps its picture meanwhile.
        """
        dock = self.dock
        try:
            z = self.engine.site_z
            # A rebuild that failed leaves no geometry to draw, whatever the
            # engine still holds.
            self.drawn = (
                self.showing
                and z is not None
                and self.engine.lattice is not None
                and self.engine.geometry_problem is None
            )
            dock.show_warnings()
            if not self.drawn:
                self.refine.stop()  # nothing drawn: no refine is owed
                # A latch holds: it ends only on a fill setting, a scope switch
                # or a reopened survey.
                self.dock.fill_flow.stop()
                self._clear_shown()
                self.slice = None
                self.window = None
                self.drawn_at = None
                dock.readout.setText(
                    "preparing the site…" if self.engine.is_running else "not prepared"
                )
                dock.site_depths_label.setText("")
                dock.legend_label.setText("")
                dock.status_label.setText(self.engine.status_text())
                dock.show_refine()
                dock.slice_changed.emit()
                dock.window_cleared.emit()
                return
            thickness, step = levels(z, dock.thickness_spin.value(), dock.step_spin.value())
            top = z.t0_ns + dock.slice_slider.value() * z.dz_ns
            window = window_on(z, top, thickness * z.dz_ns)
            if window is None:
                raise RuntimeError("the slider is off the site's time axis")
            finish = dock.site_finish.value()
            curvature = finish.method == "min_curvature"
            coverage = dock.coverage_check.isChecked()
            span = thickness * z.dz_ns
            dock.fill_picture.check_owner(SITE_OWNER)
            # Each grid is sliced once per tick: for the fills it needs, then the draw.
            sliced = None if coverage else self.engine.sliced(top, span)
            if sliced is not None and not self._fills_ready(top, span, finish, z, sliced):
                dock.show_refine()
                return
            if sliced is None and not self._footprints_ready(z):
                dock.show_refine()
                return
            # Every fill it needs is held now (`_fills_ready`), so the draw builds
            # no weights: the fills were worked out on the fill worker, which
            # also cancelled any refine list made on the plans it dropped.
            self.refine.before_draw(rebuilds=False)
            shown = self.engine.slice_at(
                top,
                thickness * z.dz_ns,
                finish=finish,
                method=dock.normalisation_panel.method(),
                manual=self.gains(),
                coverage=coverage,
                preview=curvature,
                sliced=sliced,
            )
            if self.waits_for_stretch(z, finish):
                # The picture stays, with the values it was coloured for, and
                # the landing draws (#236, the owner's choice (B)).
                dock.show_refine()
                return
            self.stretch_awaited = None
            self.slice = shown
            self.window = window
            self.drawn_at = (top, thickness * z.dz_ns)
            self._record_picture(finish)
            if shown.provisional:
                self.refine.previewed((g.engine, g.key) for g in shown.previewed.values())
            else:
                self.refine.finished(stop=not curvature)
            dock.readout.setText(readout(z, window, thickness, step))
            dock.site_depths_label.setText(
                depths_text(self.engine, shown.windows, self.velocities())
            )
            self.update_legend()
            lo_ns, hi_ns = window_times_ns(z, window)
            dock.window_changed.emit(lo_ns, hi_ns)
            dock.status_label.setText(self.status_text())
            dock.show_refine()
            dock.slice_changed.emit()
        except Exception as exc:  # noqa: BLE001 -- reached from slots and timers
            self.show_failure(str(exc))

    def show_failure(self, text: str) -> None:
        """The tick failed (or the footprints it waited for did, #236): nothing
        on the map, the error on the readout and in the message bar."""
        dock = self.dock
        # No preview stands, so no refine is owed (plan call 5).
        self.refine.stop()
        dock.fill_flow.stop()
        self._clear_shown()
        dock.status_label.setText(self.engine.status_text())
        dock.show_refine()
        self.slice = None
        self.window = None
        self.drawn_at = None
        dock.readout.setText(f"error: {text}")
        dock.site_depths_label.setText("")
        dock.legend_label.setText("")
        dock.slice_changed.emit()
        dock.window_cleared.emit()
        dock.error.emit(text)

    # ---- #193: the fills and the stretch, worked out in the background --------
    def _fills_ready(
        self, top: float, span: float, finish: SliceFinish, z: ZAxis, sliced: Any
    ) -> bool:
        """Whether the tick draws now: every fill it needs is held, or lands
        within the flow's budget. Otherwise the flow works them out on the fill
        worker, grid after grid in `ready_grids` order, and then the shared
        stretch; the map keeps its picture until `on_fill_done` draws. A latched
        (cancelled) site starts nothing and draws nothing new."""
        dock = self.dock
        flow = dock.fill_flow
        # The footprints a new lattice needs are worked out there too (#193), so
        # the landing draw gathers nothing on the GUI thread.
        if not self.engine.fills_missing(
            top, span, finish, sliced=sliced
        ) and not self.engine.footprints_missing(self.engine.lattice):
            return True
        if flow.latched:
            return False
        # A running refine list was made on the plans about to be dropped.
        self.refine.before_draw(rebuilds=True)
        return self._request_fills(top, span, finish, z, sliced)

    def _footprints_ready(self, z: ZAxis) -> bool:
        """A coverage draw needs no fill, only each grid's footprint on the
        lattice: the flow gathers any missing one on the worker (#193)."""
        engine, flow = self.engine, self.dock.fill_flow
        if not engine.footprints_missing(engine.lattice):
            return True
        if flow.latched:
            return False
        if flow.working:
            # A running request (the fills, then these footprints) draws on
            # landing; a request of another key would cancel it.
            return False
        return flow.request(
            (engine.lattice, "footprints"),
            engine.footprint_jobs,
            stretch_key=self.stretch_key(z),
        )

    def _request_fills(
        self, top: float, span: float, finish: SliceFinish, z: ZAxis, sliced: Any = None
    ) -> bool:
        """Start the fills (and the stretch) on the flow; its answer."""
        flow = self.dock.fill_flow
        engine = self.engine
        # Not what is still missing (it shrinks as each grid lands) and not what
        # the window needs (it moves with the slider and the thickness, as a
        # grid's axis ends): neither may restart the grid in flight. The key
        # moves only with the lattice, the ready grids with an axis, and cell,
        # method or max distance. On landing the tick asks again for whatever
        # its current window still lacks, as a new request on the idle flow.
        wanted = engine.fills_wanted()
        key = (engine.lattice, tuple(wanted), engine.fill_keys(wanted, finish))
        return flow.request(
            key,
            lambda: self._fill_jobs(top, span, finish, z, sliced),
            stretch_key=self.stretch_key(z),
        )

    def _fill_jobs(
        self, top: float, span: float, finish: SliceFinish, z: ZAxis, sliced: Any = None
    ) -> list[Any]:
        """The missing fills, then the shared stretch measured over them when
        one applies. The fill jobs first: making one drops that grid's held
        fill, and the stretch job reads each job's result (its docstring's
        obligation: a job for EVERY grid whose fill is not held). So with a shared
        stretch every ready grid's missing fill is made, including a grid whose
        axis ends above the shown depth: left out, its stretch stays stale, the
        rest builds its plan on the GUI thread and memory peaks at old plus new.
        The footprint jobs for the grids with no gather on this lattice follow
        the fills (#193). The stretch job is left out when the one held is for
        this very key (a final one would be replaced by a provisional one)."""
        shared = self._shared_stretch_wanted()
        fills = self.engine.fill_jobs(top, span, finish, sliced=sliced, every_grid=shared)
        jobs: list[Any] = list(fills)
        jobs.extend(self.engine.footprint_jobs())
        held = self.refine.stretch
        if shared and not (held is not None and held[0] == self.stretch_key(z)):
            jobs.append(self._stretch_job(z, {job.grid_id: job for job in fills}))
        return jobs

    def _shared_stretch_wanted(self) -> bool:
        dock = self.dock
        return (
            dock.stretch_combo.currentIndex() != 1  # not "this slice"
            and not dock.own_colours_on()  # #180: no shared stretch to measure
            and not dock.coverage_check.isChecked()
        )

    def _stretch_job(self, z: ZAxis, fills: Mapping[str, Any] | None = None) -> Any:
        dock = self.dock
        thickness, _ = levels(z, dock.thickness_spin.value(), dock.step_spin.value())
        clip: Any = UnipolarClip() if self.unipolar() else PercentileClip()
        return self.engine.stretch_job(
            thickness * z.dz_ns,
            clip,
            finish=dock.site_finish.value(),
            method=dock.normalisation_panel.method(),
            manual=self.gains(),
            fills=fills,
        )

    def _record_picture(self, finish: SliceFinish) -> None:
        res = self.res_applied
        if res is not None and self.session.is_open:
            self.dock.fill_picture.record(SITE_OWNER, res.cell, finish)

    def _clear_shown(self) -> None:
        """Nothing is drawn: no limit and no picture to go back to."""
        self.limit_shown = None
        self.stretch_awaited = None
        self.dock.fill_picture.forget()

    def waits_for_stretch(self, z: ZAxis, finish: SliceFinish) -> bool:
        """Whether this draw waits for its shared stretch with the picture kept
        (#236, the owner's choice (B)), as This grid's `_waits_for_stretch`:
        rescaled values (`values_scale`) are coloured once, by their own shared
        stretch, and only while it is being measured, so the picture never
        sticks. A new cell or a grid coming ready does not wait."""
        if self.without_stretch or self.slice is None or self.limit_shown is None:
            return False
        if not self._shared_stretch_wanted():
            return False
        key = self.stretch_key(z)
        if self.limit_shown_scale == values_scale(key):
            return False
        if self.refine.held_stretch(key) is not None:
            return False
        flow = self.dock.fill_flow
        if self.engine.weights_cached(finish):
            flow.request_stretch(key, lambda: self._stretch_job(z))
        if not flow.measuring(key):
            return False
        self.stretch_awaited = key
        return True

    def draw_without_stretch(self) -> None:
        """The stretch a draw waited for failed or was cancelled: draw on the
        slice's own limit now, without asking for it again (the next draw does)."""
        self.without_stretch = True
        try:
            self.refresh_slice()
        finally:
            self.without_stretch = False

    def on_fill_done(self) -> None:
        """The last fill landed, handed over by the worker's poll timer (never
        inside a draw, `FillFlow`): draw at whatever the panel says now."""
        if self.showing:
            self.refresh_slice()

    def on_stretch_landed(self, key: Any, limit: float, final: bool) -> None:
        """The shared stretch for `key` was measured. Kept, and the map redrawn
        with it, only while `key` is still what the panel asks for."""
        dock = self.dock
        z = self.engine.site_z
        if self.showing and key == self.stretch_awaited:
            # The draw that waited for it (#236, choice (B)) happens now.
            self.stretch_awaited = None
            self.refine.land_stretch(key, limit, final)
            self.refresh_slice()
            return
        if not self.showing or self.slice is None or z is None:
            return
        if key != self.stretch_key(z):
            return
        self.refine.land_stretch(key, limit, final)
        self.show_limit(limit, key)
        self.update_legend()
        dock.show_refine()
        dock.slice_changed.emit()

    def on_fill_cancelled(self) -> None:
        """Cancel was pressed while the site's fills were worked out
        (`FillPicture`). The picture's own grids may all hold their fills, the
        cancelled one being for a grid outside it that the shared stretch
        reads (`display_limit`): then the note says the picture stays (#236)."""
        if self.showing:
            at = self.drawn_at
            held = (
                self.slice is not None
                and at is not None
                and at == self._slider_at()  # not a fill for a new depth
                and self.engine.weights_cached(self.dock.site_finish.value(), at=at)
            )
            awaited, self.stretch_awaited = self.stretch_awaited, None
            self.dock.fill_picture.cancelled(SITE_OWNER, picture_held=held)
            if awaited is not None and self.stretch_awaited is None:
                # Choice (B) kept the picture for this stretch: never stuck.
                self.draw_without_stretch()

    def _slider_at(self) -> tuple[float, float] | None:
        """`(top_ns, thickness_ns)` the panel asks for now, as a tick takes it."""
        z = self.engine.site_z
        if z is None:
            return None
        thickness, _ = levels(z, self.dock.thickness_spin.value(), self.dock.step_spin.value())
        return z.t0_ns + self.dock.slice_slider.value() * z.dz_ns, thickness * z.dz_ns

    def fill_record(self) -> dict[str, Any]:
        return dict(self.session.slice_choices.site_resolution()) if self.session.is_open else {}

    def warnings(self) -> list[Entry]:
        """What stands in the way of the site, for the Warnings section: the
        preview note while drawn, the reason when nothing is drawn, and the
        clock warning when the site's grids are not all on one clock (some have
        no Time zero step; a site wholly on the radar clock says nothing, since
        its grids still line up). The grids counted are those the site draws or
        will draw (`grid_time_bases`): a ready grid by the steps it was
        prepared with, a queued or preparing one by its preset; a grid with no
        lines or a failed preparation is left out. A preview site still
        exports at full detail, so it says nothing about the export."""
        engine = self.engine
        entries: list[Entry] = []
        note = self.dock.fill_picture.note
        if note is not None:
            entries.append(Entry(NOTE, note))
        if self.drawn:
            if engine.preview_note:
                entries.append(Entry(NOTE, engine.preview_note))
        else:
            reason = self.problem or engine.geometry_problem
            if reason:
                entries.append(Entry(REFUSAL, f"Not drawn: {reason}"))
        source = self.source_sent or self.source()
        if source is not None:
            bases = grid_time_bases(self.session, source, engine)
            radar = [g for g, base in bases.items() if base == TIME_BASE_RADAR]
            if bases and combined_time_base(bases.values()) == TIME_BASE_MIXED:
                entries.append(Entry(WARNING, mixed_clock_note(radar)))
        return entries

    # ---- minimum curvature's refine ---------------------------------------------------
    def status_text(self) -> str:
        """The site's status line: memory and redraw time only. Refine states
        show in the indicator on the readout's row (walkthrough round 1, W1)."""
        return self.engine.status_text()

    def _on_rest(self) -> None:
        """The depth has rested: solve, in the background, the grids the tick
        on screen previewed, then any shared-stretch window still unsolved
        (plan calls 5 and 7). The rest timer's slot, so it guards its own body.

        `pending_solves` is given the tick itself, so its slices and keys are
        reused rather than taken again. A stretch already final for what is
        drawn asks for no solves (Ruling R11): asking slices and hashes every
        grid's window of every stretch window here, on the GUI thread.

        The panel is read live, so an Interpolation edit still waiting out its
        pause (`finish_debounce`) is already in `finish`. Its plans are not
        built yet, and building them here would cost seconds in this slot,
        with no wait cursor (final review M-1). Such a rest does nothing: the
        edit's tick builds under the cursor and arms the rest again.
        """
        dock = self.dock
        try:
            z, drawn, at = self.engine.site_z, self.slice, self.drawn_at
            if (
                not self.showing
                or z is None
                or drawn is None
                or at is None
                or dock.coverage_check.isChecked()
            ):
                return
            refine = self.refine
            finish = dock.site_finish.value()
            if not self.engine.weights_cached(finish, at=at):
                return
            top, thickness_ns = at
            current: list[PendingSolve] = []
            if refine.provisional:
                current = self.engine.pending_solves(top, thickness_ns, finish, drawn=drawn)
            stretch: list[PendingSolve] = []
            if (
                dock.stretch_combo.currentIndex() != 1
                and not dock.own_colours_on()  # #180: no shared stretch to measure
                and not refine.stretch_final(self.stretch_key(z))
                # Every grid's window, not only the shown ones': a grid whose fill
                # the flow is still working out would be built here, on the GUI
                # thread, and its worker's landing refused. The landing redraw or
                # the provisional stretch landing arms the rest again.
                and not dock.fill_flow.working
                and self.engine.weights_cached(finish)
            ):
                stretch = self.engine.stretch_solves(thickness_ns, finish)
            if refine.rested(current, stretch, self._on_landed, self._on_refine_error):
                self.schedule_refresh()
            else:
                dock.show_refine()
        except Exception as exc:  # noqa: BLE001 -- a QTimer.timeout slot
            dock.error.emit(f"could not start refining the site: {exc}")

    def _on_landed(self, job: Any) -> None:
        """A background solve has finished, handed over on the GUI thread. It
        lands in its grid's engine whatever is on screen, and redraws only
        when the tick on screen waits for it, or the list has ended
        (`RefineFlow.landed`): a solve for a window left behind never draws
        over the newer one. A refine callback, so it guards its own body."""
        try:
            redraw = self.refine.landed(job)
            if not self.showing:
                return
            if redraw:
                self.schedule_refresh()
            else:
                self.dock.show_refine()
        except Exception as exc:  # noqa: BLE001 -- from the refine worker's poll timer
            self.dock.error.emit(f"could not draw the refined site: {exc}")

    def _on_refine_error(self, message: str) -> None:
        """A background solve failed: say so, and leave the preview on screen,
        blanks and all, with the site's own status line."""
        try:
            self.dock.error.emit(self.refine.failed(message))
            if self.showing:
                self.dock.show_refine()
        except Exception:  # noqa: BLE001 -- from the refine worker's poll timer
            _log(f"could not report that minimum curvature failed on the site: {message}")

    # ---- display ---------------------------------------------------------------------
    def refill_palette(self) -> None:
        """Tables for the site transform's polarity, keeping the one shown if offered."""
        combo = self.dock.palette_combo
        unipolar = self.transform() != NO_TRANSFORM
        names = colormap_names(unipolar=unipolar)
        current = combo.currentText()
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItems(names)
            fallback = "amp_black_high" if unipolar else DEFAULT_COLORMAP
            combo.setCurrentText(current if current in names else fallback)
        finally:
            combo.blockSignals(False)

    def update_legend(self) -> None:
        dock = self.dock
        if dock.own_colours_on() and not dock.coverage_check.isChecked():
            # #180: the plugin names the style's range once it has drawn.
            dock.legend_label.setText("your own colours")
            return
        limit = self.display_limit()
        if dock.coverage_check.isChecked():
            dock.legend_label.setText(f"1 – {limit:.3g} traces per cell · blank = no line crossed")
            return
        base = f"0 – {limit:.3g}" if self.unipolar() else f"−{limit:.3g} – {limit:.3g}"
        # The title the combo shows, as This grid's legend does (#82).
        dock.legend_label.setText(f"{base} ({dock.site_panel.transform_combo.currentText()})")

    def unipolar(self) -> bool:
        return self.transform() != NO_TRANSFORM

    def stretch_key(self, z: ZAxis) -> tuple[Any, ...]:
        """Everything the site's shared stretch is measured over, and never
        the slider: it costs seconds on a large streaming site (Task 3's
        measurement). `values_key` is each ready grid's registration and
        line spacing (final review I2): a grid edit re-measures only when it
        changes the values drawn, never for a velocity edit."""
        dock = self.dock
        thickness, _ = levels(z, dock.thickness_spin.value(), dock.step_spin.value())
        return (
            thickness,
            self.source_sent,
            self.res_applied,
            self.engine.ready_grids,
            dock.normalisation_panel.method(),
            tuple(sorted(self.gains().items())),
            dock.site_finish.value(),
            self.unipolar(),
            self.engine.values_key(),
        )

    def display_limit(self) -> float:
        """Spec 4.5: "this slice" by default since #236, or shared across the
        site, measured after normalisation and the manual gains
        (`SiteEngine.shared_limit`) and held until `stretch_key` moves.

        Minimum curvature (plan call 7, Ruling R3): until each grid's window
        of the windows it is measured over is solved, the limit is the
        provisional one over their kriging previews (`SiteEngine.
        stretch_limit`), and it arms the site's rest while nothing is on its
        way to finish it, so the next rest queues their solves. The landing
        that ends the list drops it (`RefineFlow.stretch_limit`)."""
        dock = self.dock
        shown = self.slice
        if dock.coverage_check.isChecked():
            if shown is None:
                return 1.0
            finite = shown.array[np.isfinite(shown.array)]
            return max(1.0, float(finite.max())) if finite.size else 1.0
        clip: Any = UnipolarClip() if self.unipolar() else PercentileClip()
        if dock.stretch_combo.currentIndex() == 1:  # "this slice"
            return limit_over_slices((shown.array,), clip) if shown is not None else 1.0
        z = self.engine.site_z
        if shown is None or z is None:
            return 1.0
        finish = dock.site_finish.value()
        key = self.stretch_key(z)
        held = self.refine.held_stretch(key)
        if held is not None:
            self.show_limit(held, key)
            return held
        # Measured on the fill worker (#193): the map keeps the limit it has
        # until the stretch lands, and `on_stretch_landed` then re-emits
        # `slice_changed`. Not before the fills it reads are held (or being
        # worked out: the stretch follows them in the flow).
        flow = self.dock.fill_flow
        asks = not self.without_stretch  # not straight after its stretch failed
        if asks and self.engine.weights_cached(finish):
            flow.request_stretch(key, lambda: self._stretch_job(z))
        elif asks and not flow.working and not flow.latched and self.drawn_at is not None:
            # Some grid has no fill for these settings (its axis ends above the
            # shown depth): ask for it, with the stretch after it, rather than
            # leave the stretch stale.
            top, span = self.drawn_at
            self._request_fills(top, span, finish, z)
        # Kept only while the values are on the scale it was measured over: a
        # new cell or another grid coming ready lays out the same values again,
        # but a new thickness, source, normalisation, gain, finish or grid edit
        # rescales them, and the old limit would wash the slice out or clip it. A draw
        # of rescaled values waits for the new stretch with the picture kept
        # (`waits_for_stretch`, #236, choice (B)); it reaches here only when that
        # stretch is not being measured, and the slice shows its own limit.
        if self.limit_shown is not None and self.limit_shown_scale == values_scale(key):
            return self.limit_shown
        return limit_over_slices((shown.array,), clip)

    def show_limit(self, limit: float, key: tuple[Any, ...]) -> None:
        """`limit`, the shared stretch for `key`, is what the map layer has now."""
        self.limit_shown = limit
        self.limit_shown_scale = values_scale(key)

    def dispose(self) -> None:
        self.tick.stop()
        self.finish_debounce.stop()
        self.refine.stop()
        self.stop_fill_work()
