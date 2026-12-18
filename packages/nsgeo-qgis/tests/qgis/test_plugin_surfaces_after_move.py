"""#317, the owner's answer to Q5: a built surface that was current before its lines' files
moved stays current once the relocated site is saved. Its picks and source fingerprints and
its outliers' line keys are carried to the new paths on that save, never on open, and a
surface already stale before the move stays stale. Synthetic DZT lines, so these run on CI."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from nsgeo.relocate import Relocator
from nsgeo.slices import SurfaceSettings
from nsgeo_qgis.surface_layers import SurfaceLayers
from nsgeo_qgis.surface_plan import STALE_SUFFIX
from plugin_testing import spin_until
from qgis.core import QgsMeshLayer, QgsProject
from test_plugin_surface_build import GRID, _noop, _surface


def _report_path(surfaces, record) -> Path:
    return surfaces.folder(GRID) / f"{record.feature_id}.json"


def _with_outlier(path: Path, key: str) -> None:
    """Give the stored report one outlier on `key`, as a build that refused a pick writes."""
    report = json.loads(path.read_text(encoding="utf-8"))
    report["outliers"] = [
        {
            "line_key": key,
            "label": "FILE__001",
            "distance_m": None,
            "trace": 5,
            "time_ns": 10.0,
            "picked_m": 0.5,
            "surface_m": 0.4,
            "reason": "far from the surface",
        }
    ]
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")


def _move_and_relocate(session, tmp_path) -> tuple[Path, dict[str, Path]]:
    """Save by absolute path, close, move the data folder, and find every file again.
    Returns the survey file and where each missing file was found."""
    session.save(allow_absolute=True)
    json_path = session.json_path
    session.close_site()
    shutil.move(str(tmp_path / "raw"), str(tmp_path / "moved"))
    relocator = Relocator(json_path)
    relocator.search(tmp_path / "moved")
    assert relocator.still_missing == []
    return Path(json_path), dict(relocator.found)


@pytest.fixture
def moved_surface(built_site, tmp_path):
    """A built surface, current, with one outlier on line 0; then the data moved and found.
    Yields `(session, surfaces, record, report_path, old_key, json_path, found)`; the site
    is closed."""
    session, _, _, _, surfaces = built_site
    record, _ = _surface(built_site)
    surfaces.build([record.feature_id], progress=_noop)
    path = _report_path(surfaces, record)
    old_key = session.keys()[0]
    _with_outlier(path, old_key)
    assert surfaces.state(record.feature_id).stale == ()
    json_path, found = _move_and_relocate(session, tmp_path)
    yield session, surfaces, record, path, old_key, json_path, found


def test_a_current_surface_stays_current_once_the_relocated_site_is_saved(moved_surface):
    session, surfaces, record, path, old_key, json_path, found = moved_surface
    session.open_site(json_path, relocated=found)
    new_key = session.site.relocated_keys[old_key]
    assert new_key != old_key
    # Opening changes nothing on disk: the surface reads stale until the save.
    assert surfaces.state(record.feature_id).stale == ("picks", "source")
    session.save(allow_absolute=True)
    assert surfaces.state(record.feature_id).stale == ()
    report = json.loads(path.read_text(encoding="utf-8"))
    assert [o["line_key"] for o in report["outliers"]] == [new_key]
    assert report["inputs"] == surfaces.inputs(record.feature_id)
    assert not list(path.parent.glob("*.part"))
    # Reopened from disk, with no relocation, it is still current.
    session.close_site()
    session.open_site(json_path)
    assert surfaces.state(record.feature_id).stale == ()


def test_a_surface_stale_before_the_move_stays_stale(built_site, tmp_path):
    session, _, _, _, surfaces = built_site
    record, _ = _surface(built_site)
    surfaces.build([record.feature_id], progress=_noop)
    surfaces.set_settings(record.feature_id, SurfaceSettings(strength=0.0, window_m=0.03))
    assert surfaces.state(record.feature_id).stale == ("settings",)
    path = _report_path(surfaces, record)
    before = path.read_bytes()
    json_path, found = _move_and_relocate(session, tmp_path)
    session.open_site(json_path, relocated=found)
    session.save(allow_absolute=True)
    assert path.read_bytes() == before
    assert surfaces.state(record.feature_id).stale == ("picks", "settings", "source")


def test_a_cancelled_or_unsaved_relocation_writes_no_surface_file(moved_surface):
    session, surfaces, record, path, _old_key, json_path, found = moved_surface
    folder = path.parent
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    # Cancelled: the files were found, but the site was never opened with them.
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    # Unsaved: opened at the new places, then closed without a save.
    session.open_site(json_path, relocated=found)
    assert surfaces.state(record.feature_id).stale == ("picks", "source")
    session.close_site()
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


def test_a_second_save_leaves_the_carried_surface_alone(moved_surface):
    session, surfaces, record, path, _old_key, json_path, found = moved_surface
    session.open_site(json_path, relocated=found)
    session.save(allow_absolute=True)
    carried = path.read_bytes()
    session.save(allow_absolute=True)
    assert path.read_bytes() == carried
    assert surfaces.state(record.feature_id).stale == ()


def test_the_map_relabels_the_surface_current_on_the_save(built_site, moved_surface):
    session, surfaces, record, path, _old_key, json_path, found = moved_surface
    _, _, _, layers, _ = built_site
    project = QgsProject.instance()
    shown = SurfaceLayers(session, layers, surfaces, project=project)
    try:
        session.open_site(json_path, relocated=found)

        def name() -> str:
            mesh = [
                lyr
                for lyr in project.mapLayers().values()
                if isinstance(lyr, QgsMeshLayer) and lyr.name().startswith("Bowl")
            ]
            return mesh[0].name() if mesh else ""

        assert spin_until(lambda: name().endswith(STALE_SUFFIX))
        session.save(allow_absolute=True)
        assert spin_until(lambda: name() == "Bowl")
    finally:
        shown.dispose()
