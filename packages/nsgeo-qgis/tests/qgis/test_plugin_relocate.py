"""Opening a site whose data files have moved (#317): the session, the picks
and (below) the dialog and the plugin's Open site... path.

`moved_site` saves a site in `my site/` whose two lines live in
`drive/Survey/`, outside it (so they are saved by absolute path), with picks
on both, and then moves `drive/Survey` to `local/Survey`, as copying the data
off an external drive would.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

NAMES = ("FILE__001.DZT", "FILE__002.DZT")


@pytest.fixture
def moved_site(fake_iface, tmp_path, answer_modal):
    """Yields `(plugin, json_path, survey)`: the plugin with no site open, the
    saved site's survey file, and where its lines are now."""
    from nsgeo.geometry.placement import GridPlacement
    from nsgeo.model.survey import Line
    from nsgeo_qgis.plugin import NsgeoPlugin
    from nsgeo_qgis.session import Pick
    from plugin_testing import GRID, synthetic_dzt
    from qgis.core import QgsProject
    from qgis.PyQt.QtWidgets import QMessageBox

    # Unload asks whether to save a dirty site: discard it.
    answer_modal(QMessageBox, "question", QMessageBox.StandardButton.Discard)
    QgsProject.instance().clear()
    plugin = NsgeoPlugin(fake_iface)
    plugin.initGui()
    session = plugin.session
    folder = tmp_path / "my site"
    folder.mkdir()
    session.new_site(folder)
    session.add_grid(GRID)
    lines = []
    for i, name in enumerate(NAMES):
        path = synthetic_dzt(tmp_path / "drive" / "Survey", name, n_traces=60)
        lines.append(Line.open(path, GridPlacement("Grid A", "y", 0.5 + i, 0.0, 1, path.stem)))
    session.add_lines(lines)
    keys = session.keys()
    for line, trace in [(0, 5), (0, 55), (1, 5)]:
        plugin.layers.write_pick(
            Pick(
                line_key=keys[line],
                trace=trace,
                time_ns=10.0,
                distance_m=None,
                depth_m=None,
                velocity_m_ns=None,
                stack_json="",
                note="",
                created="2026-11-13T00:00:00+00:00",
                zero_ns=None,
            )
        )
    session.save(allow_absolute=True)
    session.close_site()
    survey = tmp_path / "local" / "Survey"
    survey.parent.mkdir()
    shutil.move(str(tmp_path / "drive" / "Survey"), str(survey))
    try:
        yield plugin, folder / "survey.nsgeo.json", survey
    finally:
        plugin.unload()
        QgsProject.instance().clear()


def _found(json_path: Path, survey: Path) -> dict[str, Path]:
    from nsgeo.relocate import Relocator

    r = Relocator(json_path)
    r.point(r.missing[0].stored, survey / NAMES[0])
    assert r.still_missing == []
    return r.found


def _pick_keys(plugin) -> list[str]:
    layer = plugin.layers.layers["picks"]
    return sorted(str(f["line_key"]) for f in layer.dataProvider().getFeatures())


# ---- the session ---------------------------------------------------------------


def test_a_moved_site_does_not_open_without_its_files(moved_site):
    from nsgeo.project import MissingFilesError

    plugin, json_path, _ = moved_site
    with pytest.raises(MissingFilesError):
        plugin.session.open_site(json_path)
    assert not plugin.session.is_open


def test_a_relocated_open_is_dirty_and_keyed_by_the_new_paths(moved_site):
    plugin, json_path, survey = moved_site
    session = plugin.session
    session.open_site(json_path, relocated=_found(json_path, survey))
    assert session.dirty
    assert sorted(session.keys()) == sorted((survey / n).resolve().as_posix() for n in NAMES)


def test_a_plain_open_is_still_clean(moved_site):
    plugin, json_path, survey = moved_site
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    plugin.session.save(allow_absolute=True)
    plugin.session.close_site()
    plugin.session.open_site(json_path)
    assert not plugin.session.dirty


def test_picks_follow_their_relocated_lines(moved_site):
    plugin, json_path, survey = moved_site
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    new = [(survey / n).resolve().as_posix() for n in NAMES]
    assert _pick_keys(plugin) == sorted([new[0], new[0], new[1]])


def test_a_relocated_open_writes_nothing_to_the_site_file(moved_site):
    plugin, json_path, survey = moved_site
    before = json_path.read_bytes()
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    assert json_path.read_bytes() == before
