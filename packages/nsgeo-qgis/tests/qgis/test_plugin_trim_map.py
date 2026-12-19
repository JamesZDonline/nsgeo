"""Trim traces on the Survey panel and the map (#241, spec §4.1-§4.2, C7).

The suggestions are faked (`find_repeats` patched) except in the real-data test, which reads
tests/data/local and asserts only trace numbers and counts.
"""

from __future__ import annotations

import time

import pytest
from nsgeo.geometry import track_from_log
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.io import dzg_for, read_dzg, read_header, trace_count
from nsgeo.model import Line, Trim
from nsgeo.suggest import Suggestion
from nsgeo_qgis import suggestions as suggestions_mod
from nsgeo_qgis.layers import SiteLayers
from nsgeo_qgis.map_link import MapLink
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui.profile_dock import ProfileDock
from nsgeo_qgis.ui.survey_dock import SurveyDock
from plugin_testing import CRS, carried_line, synthetic_dzt
from qgis.core import QgsPointXY, QgsProject
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QCoreApplication
from tests.dzg_data import local_xy
from tests.real_data import GPS_LINES

N = 700
FAKE = Suggestion(20, 29, "10 near-identical traces")
GRID = Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, CRS, 0.5)
TRIMMED = "nsgeo trimmed traces"
SUGGESTED = "nsgeo trim suggestions"


@pytest.fixture
def fake_suggestions(monkeypatch):
    monkeypatch.setattr(suggestions_mod, "find_repeats", lambda *a, **k: [FAKE])


@pytest.fixture
def rig(qgis_app, tmp_path, fake_suggestions):
    project = QgsProject.instance()
    project.clear()
    session = SiteSession()
    survey = SurveyDock(session)
    profile = ProfileDock(session)
    session.new_site(tmp_path)
    session.set_site_crs(CRS)
    layers = SiteLayers(session, project=project)
    session.add_grid(GRID)
    lines = []
    for i in range(2):
        p = synthetic_dzt(tmp_path / "raw", f"FILE__00{i + 1}.DZT", n_traces=N)
        lines.append(Line.open(p, GridPlacement("A", "y", i * 2.0, 0.0, 1, p.stem)))
    session.add_lines(lines)
    survey.follow_trim(profile)
    layers.follow_trim(profile)
    keys = session.keys()
    session.open_line(keys[0])
    session.set_profiles(keys[0], session.line_for_key(keys[0]).load())
    canvas = QgsMapCanvas()
    canvas.setDestinationCrs(layers.crs())
    link = MapLink(session, layers, canvas)
    yield session, survey, profile, layers, link, canvas, keys
    link.dispose()
    profile.close_suggestions()
    profile.deleteLater()
    survey.deleteLater()
    layers.detach()
    project.clear()


def _settled(profile, keys, seconds=60.0):
    """Wait until the dock's suggestion service has measured every key."""
    service = profile.suggestion_service
    end = time.monotonic() + seconds
    while any(service.suggestions(k) is None for k in keys) and time.monotonic() < end:
        service.settle(0.2)
        QCoreApplication.processEvents()
    assert all(service.suggestions(k) is not None for k in keys), "the suggestions never landed"
    QCoreApplication.processEvents()


def _badge(survey, key):
    return survey.item_for_key(key).text(1)


def _layer(layers, name):
    found = layers.project.mapLayersByName(name)
    return found[0] if found else None


def test_badges_count_undecided_while_on_and_vanish_when_off(rig):
    session, survey, profile, layers, link, canvas, keys = rig
    assert _badge(survey, keys[0]) == ""

    profile.set_trim_mode(True)
    _settled(profile, keys)
    assert _badge(survey, keys[0]) == "1"
    assert _badge(survey, keys[1]) == "1"

    profile.set_trim_mode(False)
    assert _badge(survey, keys[0]) == ""
    assert _badge(survey, keys[1]) == ""


def test_badge_reads_n_trimmed_when_all_decided(rig):
    session, survey, profile, layers, link, canvas, keys = rig
    profile.set_trim_mode(True)
    _settled(profile, keys)

    session.line_corrections.trim(keys[0], Trim(20, 29, "spin", "x"))
    QCoreApplication.processEvents()

    item = survey.item_for_key(keys[0])
    assert item.text(1) == "1 trimmed"
    assert item.foreground(1).color().red() == item.foreground(1).color().green() < 200
    assert _badge(survey, keys[1]) == "1"
    # A trim of one's own on a line with nothing suggested counts too.
    profile.set_trim_mode(False)
    assert item.text(1) == ""


def test_badge_reads_n_trimmed_before_the_suggestions_are_measured(rig, monkeypatch):
    """A line with trims shows its grey count while its suggestions are still being worked
    out (or could not be), not nothing."""
    session, survey, profile, layers, link, canvas, keys = rig
    monkeypatch.setattr(profile.suggestion_service, "suggestions", lambda key: None)
    session.line_corrections.trim(keys[1], Trim(5, 9))
    session.line_corrections.trim(keys[1], Trim(50, 59))
    profile.set_trim_mode(True)
    QCoreApplication.processEvents()
    item = survey.item_for_key(keys[1])
    assert item.text(1) == "2 trimmed"
    assert item.foreground(1).color().red() == item.foreground(1).color().green() < 200
    assert _badge(survey, keys[0]) == ""  # no trims, nothing measured: nothing to say
    profile.set_trim_mode(False)
    assert item.text(1) == ""


def test_badge_counts_undecided_carry_rows(rig, monkeypatch, tmp_path):
    """A GPS line's carry rows still to judge count in its badge, with no suggestions measured
    yet; Real carry takes the row out, Undo puts it back, and a tape line is unchanged."""
    session, survey, profile, layers, link, canvas, keys = rig
    monkeypatch.setattr(profile.suggestion_service, "suggestions", lambda key: None)
    session.add_lines([carried_line(tmp_path)])
    gps = session.keys()[-1]
    profile.set_trim_mode(True)
    QCoreApplication.processEvents()
    assert _badge(survey, gps) == "1"
    assert _badge(survey, keys[0]) == ""  # a tape line: nothing to say

    session.line_corrections.set_real_carry(gps, 39, 40, True)
    QCoreApplication.processEvents()
    assert _badge(survey, gps) == ""
    session.line_corrections.set_real_carry(gps, 39, 40, False)
    QCoreApplication.processEvents()
    assert _badge(survey, gps) == "1"

    session.line_corrections.set_not_a_carry(gps, 39, 40, True)
    QCoreApplication.processEvents()
    assert _badge(survey, gps) == ""
    assert _badge(survey, keys[0]) == ""
    profile.set_trim_mode(False)
    assert _badge(survey, gps) == ""


def test_badge_adds_suggestions_and_carry_rows(rig, monkeypatch, tmp_path):
    session, survey, profile, layers, link, canvas, keys = rig
    monkeypatch.setattr(profile.suggestion_service, "suggestions", lambda key: [FAKE])
    session.add_lines([carried_line(tmp_path)])
    gps = session.keys()[-1]
    profile.set_trim_mode(True)
    QCoreApplication.processEvents()
    assert _badge(survey, gps) == "2"
    session.line_corrections.set_real_carry(gps, 39, 40, True)
    QCoreApplication.processEvents()
    assert _badge(survey, gps) == "1"


def test_carry_rows_are_cached_per_line_object_and_a_bad_line_is_skipped(
    rig, monkeypatch, tmp_path
):
    session, survey, profile, layers, link, canvas, keys = rig
    monkeypatch.setattr(profile.suggestion_service, "suggestions", lambda key: None)
    session.add_lines([carried_line(tmp_path)])
    gps = session.keys()[-1]
    old = session.line_for_key(gps)
    (row,) = survey._carries_of(old)
    assert survey._carries_of(old) is survey._carries_of(old)
    assert not row.real
    session.line_corrections.set_real_carry(gps, 39, 40, True)
    new = session.line_for_key(gps)
    assert new is not old
    (row,) = survey._carries_of(new)
    assert row.real

    profile.set_trim_mode(True)
    QCoreApplication.processEvents()
    assert _badge(survey, gps) == ""
    session.line_corrections.set_real_carry(gps, 39, 40, False)

    def boom(self):
        raise RuntimeError("bad line")

    assert _badge(survey, gps) == "1"
    monkeypatch.setattr(type(new), "carries", boom)
    survey._carry_cache.clear()
    survey.rebuild()
    assert survey.tree.topLevelItemCount() > 0
    assert _badge(survey, gps) == ""


def test_badges_fill_in_for_the_grid_in_the_background(rig):
    session, survey, profile, layers, link, canvas, keys = rig
    assert session.current_key == keys[0]

    profile.set_trim_mode(True)
    _settled(profile, keys)

    # The other line was never opened.
    assert session.current_key == keys[0]
    assert _badge(survey, keys[1]) == "1"


def test_trimmed_stretch_is_dashed_on_the_map(rig):
    session, survey, profile, layers, link, canvas, keys = rig
    assert _layer(layers, TRIMMED) is None
    session.line_corrections.trim(keys[0], Trim(355, 421, "spin", "x"))

    layer = _layer(layers, TRIMMED)  # on with Trim traces off: trims are data
    assert layer is not None and not profile.trim_mode
    (feature,) = list(layer.getFeatures())
    assert (feature["line_key"], feature["first_trace"], feature["last_trace"]) == (
        keys[0],
        355,
        421,
    )
    assert feature.geometry().constGet().numPoints() == 421 - 355 + 1
    whole = link._geometries()[keys[0]]
    assert (
        QgsPointXY(feature.geometry().vertexAt(0)).distance(QgsPointXY(whole.vertexAt(355))) < 1e-6
    )
    stroke = layer.renderer().symbol().symbolLayer(0)
    assert stroke.useCustomDashPattern()
    # The lines layer itself keeps one vertex per original trace.
    line_feature = next(f for f in layers.layers["lines"].getFeatures() if f["line_key"] == keys[0])
    assert line_feature.geometry().constGet().numPoints() == N

    session.line_corrections.undo_trim(keys[0], 0)
    assert _layer(layers, TRIMMED) is None


def test_suggestions_circled_only_while_on(rig):
    session, survey, profile, layers, link, canvas, keys = rig
    assert _layer(layers, SUGGESTED) is None

    profile.set_trim_mode(True)
    _settled(profile, keys)
    layer = _layer(layers, SUGGESTED)
    assert layer is not None
    # Only the open line's, at the middle of the stretch.
    (feature,) = list(layer.getFeatures())
    assert (feature["line_key"], feature["first_trace"], feature["last_trace"]) == (keys[0], 20, 29)
    whole = link._geometries()[keys[0]]
    assert QgsPointXY(feature.geometry().asPoint()).distance(QgsPointXY(whole.vertexAt(24))) < 1e-6

    # Deciding one takes its circle away.
    session.line_corrections.trim(keys[0], Trim(20, 29, "spin", "x"))
    QCoreApplication.processEvents()
    assert _layer(layers, SUGGESTED) is None

    session.line_corrections.undo_trim(keys[0], 0)
    QCoreApplication.processEvents()
    assert _layer(layers, SUGGESTED) is not None

    profile.set_trim_mode(False)
    assert _layer(layers, SUGGESTED) is None


def test_suggestion_circles_follow_the_open_line(rig):
    session, survey, profile, layers, link, canvas, keys = rig
    profile.set_trim_mode(True)
    _settled(profile, keys)
    session.open_line(keys[1])
    QCoreApplication.processEvents()
    (feature,) = list(_layer(layers, SUGGESTED).getFeatures())
    assert feature["line_key"] == keys[1]


def test_overlays_go_with_the_site(rig):
    session, survey, profile, layers, link, canvas, keys = rig
    session.line_corrections.trim(keys[0], Trim(355, 421, "spin", "x"))
    profile.set_trim_mode(True)
    _settled(profile, keys)
    assert _layer(layers, TRIMMED) is not None and _layer(layers, SUGGESTED) is not None

    layers.detach()

    assert _layer(layers, TRIMMED) is None and _layer(layers, SUGGESTED) is None


def test_map_vertex_index_is_still_the_trace_index(rig):
    """Clicking the map at trace 600 sets the cursor to 600, with a stretch trimmed before it."""
    session, survey, profile, layers, link, canvas, keys = rig
    session.line_corrections.trim(keys[0], Trim(355, 421, "spin", "x"))
    target = QgsPointXY(link._geometries()[keys[0]].vertexAt(600))

    canvas.xyCoordinates.emit(target)
    link._dwell.timeout.emit()

    assert session.current_trace == 600


needs_gps = pytest.mark.skipif(not GPS_LINES, reason="needs the with-dzg lines in tests/data/local")


@needs_gps
def test_file016_trimmed_stretch_on_the_map(qgis_app, tmp_path):
    (path,) = [p for p in GPS_LINES if p.stem == "FILE__016"]
    header = read_header(path)
    n = trace_count(path, header)
    log = read_dzg(dzg_for(path), n)
    first = next(f for f in log.fixes if f.quality == 4)
    line = Line.open(path, track_from_log(log, local_xy(first.lat, first.lon), CRS))
    project = QgsProject.instance()
    project.clear()
    session = SiteSession()
    layers = SiteLayers(session, project=project)
    try:
        session.new_site(tmp_path)
        session.set_site_crs(CRS)
        session.add_lines([line])
        key = session.keys()[0]
        session.line_corrections.trim(key, Trim(355, 421, "spin", "x"))
        (feature,) = list(_layer(layers, TRIMMED).getFeatures())
        assert (feature["first_trace"], feature["last_trace"]) == (355, 421)
        assert feature.geometry().constGet().numPoints() == 67
        line_feature = next(layers.layers["lines"].getFeatures())
        assert line_feature.geometry().constGet().numPoints() == n
    finally:
        layers.detach()
        project.clear()
