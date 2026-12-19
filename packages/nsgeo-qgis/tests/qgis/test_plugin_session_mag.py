"""Magnetometer grids and files in the session (M19a, Task 4)."""

from __future__ import annotations

import dataclasses

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.mag import MagFile, MagSetup, default_mag_stack
from nsgeo.model.survey import Line
from nsgeo_qgis.session import SiteSession
from plugin_testing import synthetic_dzt, synthetic_grad601
from test_plugin_session import Spy


def test_set_mag_file_replaces_the_grids_file_and_announces_it(mag_site):
    session, root = mag_site
    old = session.mag.mag_file_on("M1")
    assert old is not None
    new = MagFile.open(synthetic_grad601(root / "raw" / "mag", "m1b.dat"), "M1", MagSetup())
    session.save()
    changed = Spy(session.mag_changed)
    assert session.mag.set_mag_file(new) is old
    assert len(changed.calls) == 1
    assert session.dirty
    assert session.mag.mag_file_on("M1") is new
    assert session.mag.mag_files() == [new]
    assert session.mag.mag_for_key(session.mag.mag_key(new)) is new
    with pytest.raises(KeyError):
        session.mag.mag_for_key(session.mag.mag_key(old))


def test_set_mag_file_on_an_empty_grid_returns_none(mag_site):
    session, root = mag_site
    m2 = MagFile.open(synthetic_grad601(root / "raw" / "mag", "m2.dat"), "M2", MagSetup())
    assert session.mag.set_mag_file(m2) is None
    assert [g.id for g in session.mag.mag_grids()] == ["M1", "M2"]
    assert [g.id for g in session.gpr_grids()] == ["G1"]


def test_the_same_file_cannot_sit_on_two_grids(mag_site):
    session, root = mag_site
    again = MagFile.open(session.mag.mag_file_on("M1").path, "M2", MagSetup())
    changed = Spy(session.mag_changed)
    with pytest.raises(ValueError):
        session.mag.set_mag_file(again)
    assert changed.calls == [] and session.mag.mag_file_on("M2") is None


def test_a_mag_file_cannot_go_on_a_gpr_grid(mag_site):
    session, root = mag_site
    bad = MagFile.open(synthetic_grad601(root / "raw" / "mag", "x.dat"), "G1", MagSetup())
    with pytest.raises(ValueError):
        session.mag.set_mag_file(bad)
    ghost = dataclasses.replace(bad, grid_id="nope")
    with pytest.raises(ValueError):
        session.mag.set_mag_file(ghost)
    assert len(session.mag.mag_files()) == 1


def test_dzt_lines_cannot_go_on_a_mag_grid(mag_site):
    session, root = mag_site
    path = synthetic_dzt(root / "raw" / "M1", "FILE__009.DZT")
    line = Line.open(path, GridPlacement("M1", "y", 1.0, 0.05, 1, path.stem))
    before = session.keys()
    with pytest.raises(ValueError, match="grid 'M1' is a magnetometer grid; DZT lines go on GPR"):
        session.add_lines([line])
    assert session.keys() == before


def test_moving_lines_onto_a_mag_grid_skips_and_names_each_one(mag_site):
    session, _ = mag_site
    keys = session.keys_on_grid("G1")
    outcome = session.move_lines(keys, "M1")
    assert [s.reason for s in outcome.skipped] == ["its new grid 'M1' is a magnetometer grid"] * 2
    assert session.keys_on_grid("G1") == keys
    assert not session.dirty


def test_removing_a_mag_grid_holding_a_file_needs_with_lines(mag_site):
    session, root = mag_site
    session.mag.set_mag_view(grid="M1")
    session.save()
    changed = Spy(session.mag_changed)
    with pytest.raises(ValueError, match=r"^grid 'M1' still has its magnetometer file m1\.dat;"):
        session.remove_grid("M1")
    assert changed.calls == [] and session.mag.mag_file_on("M1") is not None
    session.remove_grid("M1", with_lines=True)
    assert len(changed.calls) == 1
    assert session.mag.mag_files() == []
    assert "grid" not in session.mag.mag_view()
    assert [g.id for g in session.mag.mag_grids()] == ["M2"]
    session.save()  # still validates


def test_removing_an_empty_mag_grid_needs_nothing_more(mag_site):
    session, _ = mag_site
    session.remove_grid("M2")
    assert [g.id for g in session.mag.mag_grids()] == ["M1"]


def test_a_grids_instrument_cannot_change(mag_site):
    session, _ = mag_site
    with pytest.raises(ValueError, match="a grid's instrument cannot change"):
        session.replace_grid(dataclasses.replace(session.grid("M1"), instrument="gpr"))
    with pytest.raises(ValueError, match="a grid's instrument cannot change"):
        session.replace_grid(dataclasses.replace(session.grid("G1"), instrument="mag"))
    assert session.grid("M1").instrument == "mag"


def test_replacing_a_mag_grid_keeps_its_file(mag_site):
    session, _ = mag_site
    session.replace_grid(dataclasses.replace(session.grid("M1"), size_x=5.0))
    assert session.mag.mag_file_on("M1") is not None


def test_remove_mag_file_announces_and_dirties(mag_site):
    session, _ = mag_site
    key = session.mag.mag_key(session.mag.mag_file_on("M1"))
    session.save()
    changed = Spy(session.mag_changed)
    session.mag.remove_mag_file(key)
    assert session.mag.mag_files() == [] and session.dirty and len(changed.calls) == 1
    with pytest.raises(KeyError):
        session.mag.remove_mag_file(key)


def test_mag_view_and_setup_merge_and_dirty_only_on_change(mag_site):
    session, _ = mag_site
    session.save()
    assert session.mag.mag_view() == {}
    session.mag.set_mag_view(scope="site", cell=0.25)
    assert session.dirty
    assert session.mag.mag_view() == {"scope": "site", "cell": 0.25}
    session.save()
    session.mag.set_mag_view(cell=0.25)
    assert not session.dirty
    session.mag.set_mag_view(palette="viridis")
    assert session.mag.mag_view() == {"scope": "site", "cell": 0.25, "palette": "viridis"}
    session.mag.mag_view()["cell"] = 9  # a copy
    assert session.mag.mag_view()["cell"] == 0.25
    session.save()
    assert session.mag.mag_setup() is None
    session.mag.remember_mag_setup(MagSetup())
    assert session.dirty and session.mag.mag_setup() == MagSetup()
    session.save()
    session.mag.remember_mag_setup(MagSetup())
    assert not session.dirty
    session.mag.remember_mag_setup(MagSetup(spacing_m=0.25, first_offset_m=0.125))
    assert session.dirty


def test_mag_colours_are_a_scope(mag_site):
    session, _ = mag_site
    session.slice_choices.set_slice_colours("mag", own=True)
    assert session.slice_choices.slice_colours("mag") == {"own": True}


def test_a_saved_mag_site_reopens_with_its_files(mag_site):
    session, root = mag_site
    session.mag.set_mag_view(grid="M1")
    session.mag.remember_mag_setup(MagSetup())
    session.save()
    again = SiteSession()
    again.open_site(session.json_path)
    assert [g.id for g in again.mag.mag_grids()] == ["M1", "M2"]
    assert again.mag.mag_file_on("M1").path == session.mag.mag_file_on("M1").path
    assert again.mag.mag_file_on("M2") is None
    assert again.mag.mag_view() == {"grid": "M1"}
    assert again.mag.mag_setup() == MagSetup()
    assert again.mag.mag_key(again.mag.mag_files()[0]) == session.mag.mag_key(
        session.mag.mag_files()[0]
    )


def test_a_gpr_site_has_no_mag(qgis_app, tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.add_grid(Grid("A", (0.0, 0.0), 0.0, 5.0, 5.0, "EPSG:32616", 1.0))
    assert s.mag.mag_files() == [] and s.mag.mag_grids() == [] and s.mag.mag_setup() is None
    assert [g.id for g in s.gpr_grids()] == ["A"]


def _on_off(session, grid):
    return [(d["step"], d["enabled"]) for d in session.mag.mag_steps(grid)]


def test_a_new_mag_grid_has_the_default_steps(mag_site):
    session, _ = mag_site
    assert _on_off(session, "M1") == [
        ("mag_zero", True),
        ("mag_destripe", False),
        ("mag_despike", False),
    ]
    assert session.mag.mag_steps("M2") == default_mag_stack()
    assert [e[1] for e in session.mag.mag_stack_for("M1").entries] == [True, False, False]
    assert session.mag.mag_stack_for("M2").source is None
    with pytest.raises(KeyError):
        session.mag.mag_stack_for("G1")
    with pytest.raises(KeyError):
        session.mag.mag_steps("nope")
    assert not session.dirty


def test_changing_a_step_dirties_and_announces(mag_site):
    session, _ = mag_site
    changed = Spy(session.mag_steps_changed)
    session.mag.set_mag_step_enabled("M1", 1, True)
    assert changed.calls == [("M1",)] and session.dirty
    assert _on_off(session, "M1")[1] == ("mag_destripe", True)
    session.mag.set_mag_step_enabled("M1", 1, True)  # already on: nothing to say
    assert len(changed.calls) == 1
    session.mag.set_mag_step_params("M1", 2, {"threshold": 8.0})
    assert len(changed.calls) == 2
    assert session.mag.mag_steps("M1")[2]["params"]["threshold"] == 8.0
    with pytest.raises(ValueError):
        session.mag.set_mag_step_params("M1", 2, {"threshold": -1.0})
    assert len(changed.calls) == 2
    assert session.mag.mag_steps("M1")[2]["params"]["threshold"] == 8.0


def test_steps_can_be_added_repeated_moved_and_removed(mag_site):
    session, _ = mag_site
    changed = Spy(session.mag_steps_changed)
    session.mag.append_mag_step("M1", "mag_despike")
    session.mag.append_mag_step("M1", "mag_despike")
    names = [d["step"] for d in session.mag.mag_steps("M1")]
    assert names == ["mag_zero", "mag_destripe", "mag_despike", "mag_despike", "mag_despike"]
    assert session.mag.mag_steps("M1")[-1]["enabled"] is True
    session.mag.set_mag_step_params("M1", 4, {"window_m": 1.25})
    session.mag.move_mag_step("M1", 4, 0)
    assert session.mag.mag_steps("M1")[0]["params"]["window_m"] == 1.25
    stack = session.mag.mag_stack_for("M1")
    assert len(stack) == 5
    before = len(changed.calls)
    for _ in range(5):
        session.mag.remove_mag_step("M1", 0)
    assert len(changed.calls) == before + 5
    assert session.mag.mag_steps("M1") == []
    raw = session.mag.mag_file_on("M1").readings()
    assert session.mag.mag_stack_for("M1").result().data.tolist() == raw.tolist()
    n = len(changed.calls)
    with pytest.raises(ValueError):
        session.mag.append_mag_step("M1", "dewow")
    assert len(changed.calls) == n


def test_steps_stay_when_the_file_is_replaced_or_its_setup_changes(mag_site):
    session, root = mag_site
    session.mag.set_mag_step_enabled("M1", 1, True)
    saved = session.mag.mag_steps("M1")
    first = session.mag.mag_stack_for("M1")
    new = MagFile.open(
        synthetic_grad601(root / "raw" / "mag", "m1b.dat", value=9.0), "M1", MagSetup()
    )
    session.mag.set_mag_file(new)
    assert session.mag.mag_steps("M1") == saved
    stack = session.mag.mag_stack_for("M1")
    assert stack is not first
    assert stack.source.data is new.readings()
    session.mag.change_mag_setup("M1", MagSetup(zigzag=False))
    assert session.mag.mag_steps("M1") == saved
    now = session.mag.mag_file_on("M1")
    assert session.mag.mag_stack_for("M1").source.data is now.readings()
    assert session.mag.mag_stack_for("M1").source.setup == now.setup


def test_removing_a_mag_grid_drops_its_steps(mag_site):
    session, _ = mag_site
    session.mag.set_mag_step_enabled("M1", 1, True)
    session.mag.set_mag_step_enabled("M2", 1, True)
    session.remove_grid("M1", with_lines=True)
    assert set(session.site.mag_stacks) == {"M2"}
    session.save()  # validates
    session.mag.set_mag_step_enabled("M2", 2, True)
    session.remove_grid("M2")
    assert session.site.mag_stacks == {}
    session.save()


def test_apply_mag_steps_to_and_presets_touch_only_mag_grids(mag_site):
    session, _ = mag_site
    session.mag.set_mag_step_enabled("M1", 2, True)
    changed = Spy(session.mag_steps_changed)
    with pytest.raises(KeyError):
        session.mag.apply_mag_steps_to("M1", ["M2", "G1"])
    assert changed.calls == [] and "M2" not in session.site.mag_stacks
    assert session.mag.apply_mag_steps_to("M1", ["M1", "M2"]) == ["M2"]
    assert changed.calls == [("M2",)]
    assert session.mag.mag_steps("M2") == session.mag.mag_steps("M1")

    presets = Spy(session.presets_changed)
    session.mag.save_mag_preset(" tidy ", "M1")
    assert presets.calls == [()]
    assert session.mag.mag_preset_names() == ["tidy"]
    assert session.preset_names() == []
    session.mag.remove_mag_step("M2", 0)
    session.mag.apply_mag_preset("tidy", "M2")
    assert session.mag.mag_steps("M2") == session.mag.mag_steps("M1")
    session.mag.delete_mag_preset("tidy")
    assert session.mag.mag_preset_names() == [] and len(presets.calls) == 2
    with pytest.raises(ValueError):
        session.mag.save_mag_preset("  ", "M1")


def _rewrite(path, **kwargs):
    """Write `path` afresh, its time stamp moved on so no file system's
    granularity can hide the change."""
    import os

    before = path.stat().st_mtime_ns
    synthetic_grad601(path.parent, path.name, **kwargs)
    os.utime(path, ns=(before + 2_000_000_000, before + 2_000_000_000))


def test_the_live_stack_follows_the_file_on_disk(mag_site):
    """A `.dat` edited on disk is read afresh by the next `mag_stack_for` (#306 item 1)."""
    session, _root = mag_site
    mag = session.mag.mag_file_on("M1")
    first = session.mag.mag_stack_for("M1").result()
    assert first.notes == ("moved -6.55 nT",)
    _rewrite(mag.path, value=10.0)
    again = session.mag.mag_stack_for("M1")
    assert again.result().notes == ("moved -11.55 nT",)
    assert again.source.data[0, 0] == 10.0
    assert session.mag.mag_stack_for("M1") is again  # unchanged since: the same live stack
