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
    from nsgeo_qgis.session_parts.picks import Pick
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


def test_picks_show_on_their_relocated_lines_before_any_save(moved_site, tmp_path):
    plugin, json_path, survey = moved_site
    old = _pick_keys_on_disk(json_path)
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    new = [(survey / n).resolve().as_posix() for n in NAMES]
    assert [len(plugin.layers.picks_for(k)) for k in new] == [2, 1]
    assert all(p.line_key in new for k in new for p in plugin.layers.picks_for(k))
    # The GeoPackage still files them under the old paths until a save.
    assert _pick_keys_on_disk(json_path) == old


def test_unsaved_relocation_leaves_picks_under_the_old_paths(moved_site, tmp_path):
    plugin, json_path, survey = moved_site
    old = _pick_keys_on_disk(json_path)
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    plugin.session.close_site()
    # The files come back to their old place, and the site opens as saved.
    shutil.move(str(survey), str(tmp_path / "drive" / "Survey"))
    plugin.session.open_site(json_path)
    assert _pick_keys_on_disk(json_path) == old
    keys = plugin.session.keys()
    assert [len(plugin.layers.picks_for(k)) for k in keys] == [2, 1]


def test_a_pick_made_before_the_save_is_filed_with_the_others(moved_site):
    from nsgeo_qgis.session_parts.picks import Pick

    plugin, json_path, survey = moved_site
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    new = (survey / NAMES[1]).resolve().as_posix()
    plugin.layers.write_pick(
        Pick(
            line_key=new,
            trace=30,
            time_ns=12.0,
            distance_m=None,
            depth_m=None,
            velocity_m_ns=None,
            stack_json="",
            note="",
            created="2026-11-13T00:00:00+00:00",
            zero_ns=None,
        )
    )
    assert len(plugin.layers.picks_for(new)) == 2
    old_keys = set(_pick_keys_on_disk(json_path))
    assert new not in old_keys
    plugin.session.save(allow_absolute=True)
    assert _pick_keys_on_disk(json_path).count(new) == 2


def test_a_relocated_open_writes_nothing_to_the_site_file(moved_site):
    plugin, json_path, survey = moved_site
    before = json_path.read_bytes()
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    assert json_path.read_bytes() == before


# ---- the dialog ------------------------------------------------------------------


def _dialog(json_path: Path):
    from nsgeo.relocate import Relocator
    from nsgeo_qgis.ui.relocate_dialog import RelocateDialog

    return RelocateDialog(Relocator(json_path))


def _rows(dialog) -> list[tuple[str, str, str]]:
    group = dialog.tree.topLevelItem(0)
    return [tuple(group.child(i).text(c) for c in range(3)) for i in range(group.childCount())]


def test_the_dialog_lists_the_missing_files_by_their_old_folder(moved_site, tmp_path):
    _, json_path, _ = moved_site
    dialog = _dialog(json_path)
    assert dialog.windowTitle() == "Find moved data files"
    assert dialog.tree.topLevelItemCount() == 1
    group = dialog.tree.topLevelItem(0)
    assert group.text(0) == str(tmp_path / "drive" / "Survey")
    assert group.text(2) == "2 of 2 missing"
    assert _rows(dialog) == [(n, "GPR line", "missing") for n in NAMES]
    assert not dialog.open_button.isEnabled()
    assert dialog.status.text() == "2 files are still missing."


def test_locating_one_file_finds_the_rest_and_turns_open_on(moved_site):
    _, json_path, survey = moved_site
    dialog = _dialog(json_path)
    dialog.locate(dialog.relocator.missing[1].stored, survey / NAMES[1])
    assert _rows(dialog) == [(n, "GPR line", str(survey / n)) for n in NAMES]
    assert dialog.tree.topLevelItem(0).text(2) == "all found"
    assert dialog.open_button.isEnabled()
    assert dialog.found() == {m.stored: survey / m.expected.name for m in dialog.relocator.missing}


def test_the_locate_button_asks_where_the_selected_file_is(moved_site, answer_modal):
    from qgis.PyQt.QtWidgets import QFileDialog

    _, json_path, survey = moved_site
    dialog = _dialog(json_path)
    calls = answer_modal(QFileDialog, "getOpenFileName", (str(survey / NAMES[1]), ""))
    dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0).child(1))
    dialog.locate_button.click()
    assert NAMES[1] in calls[0][0][1]
    assert dialog.open_button.isEnabled()


def test_locate_is_off_until_a_file_is_chosen(moved_site):
    _, json_path, _ = moved_site
    dialog = _dialog(json_path)
    assert not dialog.locate_button.isEnabled()
    dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0).child(0))
    assert dialog.locate_button.isEnabled()


def test_search_asks_which_file_when_a_name_is_found_twice(moved_site, tmp_path, answer_modal):
    from qgis.PyQt.QtWidgets import QFileDialog, QInputDialog

    _, json_path, survey = moved_site
    backup = tmp_path / "local" / "Backup"
    backup.mkdir()
    shutil.copy(survey / NAMES[0], backup / NAMES[0])
    dialog = _dialog(json_path)
    answer_modal(QFileDialog, "getExistingDirectory", str(tmp_path / "local"))
    asked = answer_modal(QInputDialog, "getItem", (str(backup / NAMES[0]), True))
    dialog.search_button.click()
    assert len(asked) == 1
    assert asked[0][0][2] == f"{NAMES[0]} is in more than one place. Which is the site's?"
    assert sorted(asked[0][0][3]) == sorted([str(backup / NAMES[0]), str(survey / NAMES[0])])
    found = dialog.found()
    assert found[dialog.relocator.missing[0].stored] == backup / NAMES[0]
    assert dialog.open_button.isEnabled()


def test_a_refused_file_says_why(moved_site, tmp_path):
    _, json_path, _ = moved_site
    fake = tmp_path / "fake" / NAMES[0]
    fake.parent.mkdir()
    fake.write_bytes(b"not radar data")
    dialog = _dialog(json_path)
    dialog.locate(dialog.relocator.missing[0].stored, fake)
    now = _rows(dialog)[0][2]
    assert now.startswith("not used: cannot be read")
    assert dialog.status.text().startswith(f"{NAMES[0]} was not used: cannot be read")
    assert not dialog.open_button.isEnabled()


# ---- the plugin's Open site... --------------------------------------------------


def _open_through_the_dialog(plugin, json_path, answer_modal, drive_dialog, driver):
    from nsgeo_qgis.ui.relocate_dialog import RelocateDialog
    from qgis.PyQt.QtWidgets import QFileDialog

    answer_modal(QFileDialog, "getOpenFileName", (str(json_path), ""))
    shown = drive_dialog(RelocateDialog, "show", driver)
    plugin.site_files.open_site()
    return shown


def test_open_site_finds_moved_files_and_opens_dirty(
    moved_site, fake_iface, answer_modal, drive_dialog
):
    plugin, json_path, survey = moved_site

    def driver(dialog):
        dialog.locate(dialog.relocator.missing[0].stored, survey / NAMES[0])
        dialog.accept()

    shown = _open_through_the_dialog(plugin, json_path, answer_modal, drive_dialog, driver)
    assert len(shown) == 1
    assert plugin.session.is_open and plugin.session.dirty
    assert sorted(plugin.session.keys()) == sorted((survey / n).resolve().as_posix() for n in NAMES)
    text = fake_iface.messageBar().currentItem().text()
    assert text == "2 files were found in new places. Save the site to record them."
    assert plugin.site_files.relocate_dialog is None


def test_cancel_leaves_the_site_file_untouched(moved_site, answer_modal, drive_dialog):
    plugin, json_path, survey = moved_site
    before = json_path.read_bytes()

    def driver(dialog):
        dialog.locate(dialog.relocator.missing[0].stored, survey / NAMES[0])
        dialog.reject()

    _open_through_the_dialog(plugin, json_path, answer_modal, drive_dialog, driver)
    assert not plugin.session.is_open
    assert json_path.read_bytes() == before
    assert plugin.site_files.relocate_dialog is None


def test_cancel_keeps_the_current_site_open(moved_site, tmp_path, answer_modal, drive_dialog):
    plugin, json_path, _ = moved_site
    other = tmp_path / "other site"
    other.mkdir()
    plugin.session.new_site(other)
    _open_through_the_dialog(plugin, json_path, answer_modal, drive_dialog, lambda d: d.reject())
    assert plugin.session.json_path == other / "survey.nsgeo.json"


def test_saving_records_files_moved_into_the_site_folder_as_relative(
    moved_site, tmp_path, answer_modal, drive_dialog
):
    plugin, json_path, survey = moved_site
    inside = json_path.parent / "Survey"
    shutil.move(str(survey), str(inside))

    def driver(dialog):
        dialog.locate(dialog.relocator.missing[0].stored, inside / NAMES[0])
        dialog.accept()

    _open_through_the_dialog(plugin, json_path, answer_modal, drive_dialog, driver)
    # The fixture answers any question with Discard, so a save that asked
    # about absolute paths would return False here.
    assert plugin.site_files.save_with_prompt()
    assert not plugin.session.dirty
    import json

    doc = json.loads(json_path.read_text())
    assert [e["path"] for e in doc["lines"]] == [f"Survey/{n}" for n in NAMES]


def test_a_second_open_while_the_dialog_is_open_shows_that_one(
    moved_site, fake_iface, answer_modal, drive_dialog
):
    plugin, json_path, _ = moved_site
    shown = _open_through_the_dialog(plugin, json_path, answer_modal, drive_dialog, lambda d: None)
    first = plugin.site_files.relocate_dialog
    assert first is not None
    plugin.site_files.open_site()
    assert plugin.site_files.relocate_dialog is first
    assert len(shown) == 2 and shown[1] is first
    text = fake_iface.messageBar().currentItem().text()
    assert text == "Close the open Find moved data files dialog first."
    # Teardown's unload() rejects it, which opens nothing.


def test_picks_keep_their_new_keys_once_the_site_is_saved(moved_site):
    plugin, json_path, survey = moved_site
    plugin.session.open_site(json_path, relocated=_found(json_path, survey))
    plugin.session.save(allow_absolute=True)
    plugin.session.close_site()
    new = [(survey / n).resolve().as_posix() for n in NAMES]
    assert _pick_keys_on_disk(json_path) == sorted([new[0], new[0], new[1]])


def _pick_keys_on_disk(json_path: Path) -> list[str]:
    """The `picks` rows' line keys, read from the site's GeoPackage itself."""
    import sqlite3

    (package,) = json_path.parent.glob("*.gpkg")
    with sqlite3.connect(package) as db:
        return sorted(row[0] for row in db.execute("SELECT line_key FROM picks"))
