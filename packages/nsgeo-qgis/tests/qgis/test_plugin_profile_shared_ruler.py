"""M17c Plan B (#134), spec §4.3: a GPS line in a grid is drawn on the grid's ruler.

A GPS line placed in a grid and running along one of its axes is drawn at the metres its
traces project onto that axis, against the same ruler as the grid's tape lines, so zigzag
lines line up and one walked toward the low end is mirrored. A line at an angle, in no
grid or in a grid the site no longer has is drawn at walked distance, as before. Picks on
a ruled line record the ruler metre.

Synthetic lines only, at the made-up place of `tests/dzg_data.py`.
"""

from __future__ import annotations

import math
import time

import numpy as np
import pytest
from nsgeo.geometry import Grid, GridPlacement, wheel_on_ruler
from nsgeo.model import Line
from nsgeo_qgis import suggestions as suggestions_mod
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui import profile_dock as profile_dock_mod
from nsgeo_qgis.ui.gps_import_dialog import lonlat_to_xy
from nsgeo_qgis.ui.profile_dock import ProfileDock
from nsgeo_qgis.ui.trace_axis import TraceAxis
from plugin_testing import (
    CRS,
    LAT0,
    LON0,
    M_PER_DEG,
    open_gps,
    synthetic_dzt,
    synthetic_gps_dzt,
)
from qgis.core import QgsCoordinateReferenceSystem
from qgis.PyQt.QtCore import QCoreApplication

N = 60
TPM = 10.0
#: Where the grid's origin sits, in metres south-west of the made-up place.
BACK = 1.0


def _grid() -> Grid:
    """Grid A, its +Y north, with the made-up place `BACK` metres in from its corner."""
    x, y = lonlat_to_xy(QgsCoordinateReferenceSystem(CRS))(np.array([LON0]), np.array([LAT0]))
    return Grid("A", (float(x[0]) - BACK, float(y[0]) - BACK), 0.0, 4.0, 6.0, CRS, 0.5)


def _walk(folder, name, fixes, *, grid_id="A", even=False):
    """A GPS line with a fix at each trace of `fixes` ({trace: (metres north, metres east)}
    of the made-up place), straight between them."""
    import dataclasses

    east_deg = M_PER_DEG * math.cos(math.radians(LAT0))
    track = [
        (t, LAT0 + n / M_PER_DEG, LON0 + e / east_deg, 4) for t, (n, e) in sorted(fixes.items())
    ]
    path = synthetic_gps_dzt(folder, name, track, n_traces=N, traces_per_metre=TPM)
    line = open_gps(path, grid_id=grid_id)
    if even:
        line = dataclasses.replace(line, placement=dataclasses.replace(line.placement, even=True))
    return line


def _up(folder, name="FILE__001.DZT", **kw):
    """Walked north at 0.1 m a trace, from the made-up place."""
    return _walk(folder, name, {0: (0.0, 0.0), N - 1: (5.9, 0.0)}, **kw)


def _down(folder, name="FILE__002.DZT", **kw):
    """Walked south at 0.1 m a trace, half a metre east of `_up`, back to its start."""
    return _walk(folder, name, {0: (5.9, 0.5), N - 1: (0.0, 0.5)}, **kw)


def _carried_down(folder, name="FILE__003.DZT", **kw):
    """Walked south, carried 2.1 m between traces 39 and 40 for one wheel step."""
    fixes = {0: (8.0, 1.0), 39: (4.1, 1.0), 40: (2.0, 1.0), N - 1: (0.1, 1.0)}
    return _walk(folder, name, fixes, **kw)


def _carried_up(folder, name="FILE__004.DZT", **kw):
    """Walked north, carried 2.1 m between traces 39 and 40 for one wheel step."""
    fixes = {0: (0.0, 1.5), 39: (3.9, 1.5), 40: (6.0, 1.5), N - 1: (7.9, 1.5)}
    return _walk(folder, name, fixes, **kw)


@pytest.fixture
def shown(qgis_app, tmp_path, monkeypatch):
    monkeypatch.setattr(suggestions_mod, "find_repeats", lambda *a, **k: [])
    session = SiteSession()
    dock = ProfileDock(session)
    dock.resize(900, 460)
    dock.show()
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    session.add_grid(_grid())
    yield session, dock, tmp_path / "raw"
    dock.close_suggestions()
    dock.hide()
    dock.deleteLater()


def _add(session, *lines):
    session.add_lines(list(lines))
    return session.keys()[-len(lines) :]


def _show(session, key):
    session.open_line(key)
    session.set_profiles(key, session.line_for_key(key).load())
    QCoreApplication.processEvents()


def _drawn(dock):
    """The metres the view draws each trace at (its centre's place on the axis)."""
    view = dock.view
    return np.asarray(view.metres_at_trace_units(np.arange(view.transform.n_traces) + 0.5))


def _ruled(session, key):
    line = session.line_for_key(key)
    return line.ruled(session.grid_for_line(line))


def _trim_on(dock, key, seconds=60.0):
    dock.trim_button.click()
    assert dock.trim_button.isChecked()
    service = dock.suggestion_service
    end = time.monotonic() + seconds
    while service.suggestions(key) is None and time.monotonic() < end:
        service.settle(0.2)
        QCoreApplication.processEvents()
    QCoreApplication.processEvents()


def test_zigzag_gps_lines_share_the_grid_ruler_and_the_reversed_one_mirrors(shown):
    session, dock, raw = shown
    up, down = _add(session, _up(raw), _down(raw))
    _show(session, up)
    assert dock.view.ruler is not None and dock.view.ruler.key == ("A", "y")
    assert not dock.view.transform.mirrored
    assert dock.view._distance_caption().endswith("→")
    _show(session, down)
    assert dock.view.ruler is not None and dock.view.ruler.key == ("A", "y")
    assert dock.view.transform.mirrored
    assert dock.view._distance_caption().endswith("←")  # walked toward the low end


def test_a_feature_draws_at_the_same_metre_on_both(shown):
    session, dock, raw = shown
    up, down = _add(session, _up(raw), _down(raw))
    _show(session, up)
    on_up = _drawn(dock)
    _show(session, down)
    on_down = _drawn(dock)
    # Trace i of the line walked north and trace 59 - i of the one walked back are at the
    # same place along the grid.
    for i in (5, 20, 33, 50):
        assert on_up[i] == pytest.approx(on_down[N - 1 - i], abs=0.05), i
    assert on_up[20] == pytest.approx(BACK + 2.0, abs=0.05)  # metres on the ruler, not walked


def test_a_tape_and_a_gps_line_share_one_ruler(shown):
    session, dock, raw = shown
    tape_path = synthetic_dzt(raw, "FILE__005.DZT", n_traces=N, traces_per_metre=TPM)
    tape_line = Line.open(tape_path, GridPlacement("A", "y", 0.5, 0.0, 1, "one"))
    tape, gps = _add(session, tape_line, _carried_up(raw))
    _show(session, tape)
    tape_ruler, tape_drawn = dock.view.ruler, _drawn(dock)
    _show(session, gps)
    gps_ruler, gps_drawn = dock.view.ruler, _drawn(dock)
    assert tape_ruler.key == gps_ruler.key == ("A", "y")
    assert tape_ruler == gps_ruler
    every = np.concatenate([tape_drawn, gps_drawn])
    assert gps_drawn.max() > 6.0  # past the grid's far edge: the GPS line widens the ruler
    for ruler in (tape_ruler, gps_ruler):
        assert ruler.lo_m <= every.min() and ruler.hi_m >= every.max()


@pytest.mark.parametrize("where", ["at an angle", "in no grid"])
def test_a_gps_line_at_an_angle_or_in_no_grid_is_drawn_walked(shown, where):
    session, dock, raw = shown
    if where == "at an angle":
        line = _walk(raw, "FILE__006.DZT", {0: (4.0, 4.0), N - 1: (0.0, 0.0)})
    else:
        line = _down(raw, grid_id=None)
    (key,) = _add(session, line)
    _show(session, key)
    assert dock.view.ruler is None
    np.testing.assert_allclose(_drawn(dock), line.distance_along())
    assert not dock.view.transform.mirrored


def test_a_gps_line_whose_grid_is_missing_is_drawn_walked(shown, monkeypatch):
    # Review Focus 1: a grid deleted, or a stale file: no ruler, walked distance, no error.
    session, dock, raw = shown
    logged = []
    monkeypatch.setattr(profile_dock_mod, "_log", lambda *a, **k: logged.append((a, k)))
    line = _down(raw, grid_id="Z")
    (key,) = _add(session, line)
    _show(session, key)
    dock._on_geometry_changed()
    assert dock.view.ruler is None
    np.testing.assert_allclose(_drawn(dock), line.distance_along())
    assert not dock.view.transform.mirrored
    assert logged == []


def test_trim_traces_on_a_reversed_ruled_line_starts_at_its_ruled_start(shown):
    session, dock, raw = shown
    (key,) = _add(session, _carried_down(raw))
    _show(session, key)
    _trim_on(dock, key)
    line = session.line_for_key(key)
    ruled = _ruled(session, key)
    wheel = wheel_on_ruler(line.distance_along(), ruled.distance, TPM)
    assert wheel is not None
    np.testing.assert_allclose(_drawn(dock), wheel[0])
    assert wheel[0][0] == pytest.approx(ruled.distance[0])
    assert isinstance(dock.view.transform.axis, TraceAxis)
    assert dock.view.transform.mirrored
    assert dock.view.ruler.key == ("A", "y")


def test_an_even_gps_line_on_a_ruler_is_drawn_at_equal_steps(shown):
    session, dock, raw = shown
    (key,) = _add(session, _carried_up(raw, even=True))
    _show(session, key)
    ruled = _ruled(session, key)
    assert dock.view.transform.axis is None
    assert dock.view.ruler.key == ("A", "y")
    np.testing.assert_allclose(_drawn(dock), ruled.distance)
    np.testing.assert_allclose(np.diff(_drawn(dock)), np.diff(ruled.distance)[0])


def test_an_even_ruled_line_with_trim_traces_on(shown):
    # Review Focus 3: drawn as an Even line is while trimming (one column per trace, the
    # wheel gives nothing for Even), on the same ruler, never at walked distance.
    session, dock, raw = shown
    (key,) = _add(session, _carried_down(raw, even=True))
    _show(session, key)
    _trim_on(dock, key)
    ruled = _ruled(session, key)
    assert dock.view.transform.axis is None
    assert dock.view.ruler is not None and dock.view.ruler.key == ("A", "y")
    np.testing.assert_allclose(_drawn(dock), ruled.distance)
    assert dock.view.transform.mirrored


def test_a_destagger_redraws_on_the_same_ruler(shown):
    # Review Focus 5: the profile follows the shift, on the same ruler.
    session, dock, raw = shown
    (key,) = _add(session, _down(raw))
    _show(session, key)
    before, ruler_key = _drawn(dock), dock.view.ruler.key
    session.line_corrections.set_travel_shift([key], 0.3)
    QCoreApplication.processEvents()
    assert dock.view.ruler is not None and dock.view.ruler.key == ruler_key
    after = _drawn(dock)
    np.testing.assert_allclose(after, _ruled(session, key).distance)
    # Walked south: every trace 0.3 m further south, so 0.3 m lower on the ruler.
    np.testing.assert_allclose((after - before)[1:-1], -0.3, atol=0.02)


def test_a_pick_on_a_ruled_gps_line_records_the_ruler_metre(shown):
    session, dock, raw = shown
    (key,) = _add(session, _down(raw))
    ruled = _ruled(session, key)
    t = 20
    assert session.picks.derived_pick_fields(key, t, 10.0)[0] == ruled.distance[t]
    walked = session.line_for_key(key).distance_along()[t]
    assert abs(ruled.distance[t] - walked) > 1.0  # the ruler's metre, not the walked one


def test_a_pick_off_a_ruler_records_the_walked_metre(shown):
    session, dock, raw = shown
    (key,) = _add(session, _down(raw, grid_id=None))
    t = 20
    walked = session.line_for_key(key).distance_along()[t]
    assert session.picks.derived_pick_fields(key, t, 10.0)[0] == walked


# ---- the ruled-line cache (spec §5 Speed) --------------------------------------------------


@pytest.fixture
def counted(monkeypatch):
    """The file names `Line.ruled` is computed for, in order."""
    seen: list[str] = []
    original = Line.ruled

    def ruled(self, grid):
        seen.append(self.path.name)
        return original(self, grid)

    monkeypatch.setattr(Line, "ruled", ruled)
    return seen


def _four(session, raw):
    return _add(session, _up(raw), _down(raw), _carried_up(raw), _carried_down(raw))


def test_a_second_render_of_a_ruled_line_computes_no_ruled_line(shown, counted):
    session, dock, raw = shown
    keys = _four(session, raw)
    _show(session, keys[0])
    assert dock.view.ruler is not None and dock.view.ruler.key == ("A", "y")
    counted.clear()
    dock._render()
    assert counted == []
    _show(session, keys[1])  # another line on the same grid: every line is ruled already
    assert counted == []


def test_a_placement_change_recomputes_that_line_only(shown, counted):
    session, dock, raw = shown
    keys = _four(session, raw)
    _show(session, keys[0])
    counted.clear()
    session.line_corrections.set_travel_shift([keys[1]], 0.3)
    QCoreApplication.processEvents()
    assert counted == ["FILE__002.DZT"]
    np.testing.assert_allclose(
        session.ruled_for(session.line_for_key(keys[1])).distance, _ruled(session, keys[1]).distance
    )


def test_a_grid_edit_recomputes_every_line_on_it(shown, counted):
    import dataclasses

    session, dock, raw = shown
    keys = _four(session, raw)
    _show(session, keys[0])
    counted.clear()
    session.replace_grid(dataclasses.replace(session.grid("A"), size_y=7.0))
    QCoreApplication.processEvents()
    assert sorted(counted) == [f"FILE__00{i}.DZT" for i in range(1, 5)]


def test_the_cache_is_emptied_when_the_site_closes(shown, counted):
    session, dock, raw = shown
    keys = _four(session, raw)
    line = session.line_for_key(keys[0])
    first = session.ruled_for(line)
    assert first is not None and session.ruled_for(line) is first
    path = session.json_path
    session.save()
    session.close_site()
    session.open_site(path)
    counted.clear()
    again = session.ruled_for(session.line_for_key(keys[0]))
    assert counted == ["FILE__001.DZT"] and again is not first


def test_ruled_for_is_none_off_a_ruler(shown):
    session, dock, raw = shown
    angled = _walk(raw, "FILE__006.DZT", {0: (4.0, 4.0), N - 1: (0.0, 0.0)})
    keys = _add(session, angled, _down(raw, grid_id=None), _down(raw, "FILE__007.DZT", grid_id="Z"))
    for key in keys:
        assert session.ruled_for(session.line_for_key(key)) is None


def test_picks_on_a_ruled_line_read_it_once(shown, counted):
    session, dock, raw = shown
    (key,) = _add(session, _down(raw))
    counted.clear()
    got = [session.picks.derived_pick_fields(key, t, 10.0)[0] for t in (5, 20, 40)]
    assert counted == ["FILE__002.DZT"]
    np.testing.assert_allclose(got, _ruled(session, key).distance[[5, 20, 40]])


def test_a_zoom_carries_to_a_mirrored_neighbour_in_ruler_metres(shown):
    session, dock, raw = shown
    up, down = _add(session, _up(raw), _down(raw))
    _show(session, up)
    r = dock.view.image_rect()
    dock.view.zoom_at(4.0, r.width() / 2, r.height() / 2)
    held = dock.view.window_m()
    assert held is not None and held[1] - held[0] < 4.0  # really zoomed in
    assert not dock.view.transform.mirrored
    _show(session, down)
    assert dock.view.ruler.key == ("A", "y")
    assert dock.view.transform.mirrored
    assert dock.view.window_m() == pytest.approx(held, abs=0.05)


def test_the_cache_does_not_grow_with_every_edit(shown):
    session, dock, raw = shown
    (key,) = _add(session, _down(raw))
    for i in range(40):
        session.line_corrections.set_travel_shift([key], 0.01 * (i + 1))
        assert session.ruled_for(session.line_for_key(key)) is not None
    assert len(session._ruled) <= 2 * len(session.keys()) + 8
