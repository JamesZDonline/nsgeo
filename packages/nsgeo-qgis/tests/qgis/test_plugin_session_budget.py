"""#32: the session keeps the samples of the lines it has shown under a byte budget.

Each test sets the budget from one line's measured cost, so the synthetic lines'
size does not matter.
"""

from __future__ import annotations

import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.processing import build_step
from nsgeo_qgis import session as session_module
from nsgeo_qgis.session import SiteSession
from plugin_testing import synthetic_dzt

GRID = Grid("A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32616", 0.5)
N_LINES = 6


@pytest.fixture
def site(qgis_app, tmp_path):
    s = SiteSession()
    s.new_site(tmp_path)
    s.add_grid(GRID)
    lines = []
    for i in range(N_LINES):
        p = synthetic_dzt(tmp_path / "raw", f"FILE__00{i + 1}.DZT", n_traces=60)
        lines.append(Line.open(p, GridPlacement("A", "y", i * 0.5, 0.0, 1, p.stem)))
    s.add_lines(lines)
    return s


def _load(s: SiteSession, key: str) -> None:
    """What a hover does once the background read lands: store the samples,
    then the Profile panel runs the stack to draw it."""
    s.set_profiles(key, s.line_for_key(key).load())
    s.stack_for(key, insert=False).result()


def _line_cost(s: SiteSession, key: str) -> int:
    before = s.loaded_bytes()
    _load(s, key)
    cost = s.loaded_bytes() - before
    assert cost > 0
    return cost


def _loaded(s: SiteSession) -> list[str]:
    return [k for k in s.keys() if s.profiles_for(k) is not None]  # noqa: SIM118 -- not a dict


def test_the_budget_is_512_megabytes():
    assert session_module.LOADED_LINES_BUDGET_BYTES == 512 * 1024 * 1024


def test_loaded_bytes_counts_samples_and_the_stack_results(site):
    keys = site.keys()
    site.open_line(keys[0])
    site.append_step(keys[0], build_step("dewow", window_ns=4.0))
    raw_only = site.line_for_key(keys[0]).load()
    site.set_profiles(keys[0], raw_only)
    after_load = site.loaded_bytes()
    assert after_load >= sum(p.data.nbytes for p in raw_only)
    site.stack_for(keys[0]).result()
    assert site.loaded_bytes() > after_load  # the step's result counts too


def test_the_least_recently_shown_lines_go_first(site, monkeypatch):
    keys = site.keys()
    cost = _line_cost(site, keys[0])
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", int(cost * 3.5))
    for key in keys[1:]:
        _load(site, key)
    # Lines 0..5 loaded in order; the check at each load evicts the oldest.
    assert _loaded(site) == keys[-3:]


def test_showing_a_loaded_line_makes_it_the_most_recent(site, monkeypatch):
    keys = site.keys()
    cost = _line_cost(site, keys[0])
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", int(cost * 3.5))
    _load(site, keys[1])
    _load(site, keys[2])
    site.set_preview(keys[0], 0)  # keys[0] is shown again: now the most recent
    site.clear_preview()
    _load(site, keys[3])
    _load(site, keys[4])
    assert keys[0] in _loaded(site)
    assert keys[1] not in _loaded(site)


def test_evicting_a_line_drops_its_stack_results_but_keeps_its_steps(site, monkeypatch):
    keys = site.keys()
    site.open_line(keys[0])
    site.append_step(keys[0], build_step("dewow", window_ns=4.0))
    _load(site, keys[0])
    stack = site.stack_for(keys[0])
    assert stack.cache_size == 1
    site.open_line(keys[1])
    site.open_line(keys[2])  # keys[0] is now neither working nor the previous working line
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", 1)
    _load(site, keys[2])

    assert site.profiles_for(keys[0]) is None
    assert stack.source is None and stack.cache_size == 0 and stack.held_records() == []
    assert [s.name for s, _ in site.stack_for(keys[0]).entries] == ["dewow"]
    assert site.stack_for(keys[0]) is stack


def test_an_evicted_line_loads_again_when_it_is_shown(site, monkeypatch):
    keys = site.keys()
    _load(site, keys[0])
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", 1)
    site.set_preview(keys[1], 0)
    _load(site, keys[1])
    assert site.profiles_for(keys[0]) is None
    site.open_line(keys[0])
    _load(site, keys[0])
    assert site.profiles_for(keys[0]) is not None
    assert site.stack_for(keys[0]).source is not None


def test_the_working_line_stays_even_when_it_alone_is_over_the_budget(site, monkeypatch):
    keys = site.keys()
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", 1)
    site.open_line(keys[0])
    _load(site, keys[0])
    assert _loaded(site) == [keys[0]]
    assert site.stack_for(keys[0]).source is not None


def test_the_previewed_line_and_the_previous_working_line_stay(site, monkeypatch):
    keys = site.keys()
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", 1)
    site.open_line(keys[0])
    _load(site, keys[0])
    site.open_line(keys[1])
    _load(site, keys[1])
    site.set_preview(keys[2], 0)
    _load(site, keys[2])
    # Working keys[1], previous working keys[0], previewed keys[2].
    assert _loaded(site) == keys[:3]

    site.set_preview(keys[3], 0)  # keys[2] is no longer on screen
    _load(site, keys[3])
    assert _loaded(site) == [keys[0], keys[1], keys[3]]

    site.open_line(keys[3])  # previous working is now keys[1]; keys[0] goes
    assert _loaded(site) == [keys[1], keys[3]]


def test_toggling_between_two_lines_never_reloads(site, monkeypatch):
    keys = site.keys()
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", 1)
    site.open_line(keys[0])
    _load(site, keys[0])
    site.open_line(keys[1])
    _load(site, keys[1])
    for _ in range(3):
        site.open_line(keys[0])
        site.open_line(keys[1])
        assert _loaded(site) == keys[:2]


def test_a_closed_site_holds_nothing(site):
    keys = site.keys()
    site.open_line(keys[0])
    _load(site, keys[0])
    assert site.loaded_bytes() > 0
    site.close_site()
    assert site.loaded_bytes() == 0


def test_listeners_see_the_line_already_dropped(site, monkeypatch):
    """Eviction runs before `line_opened`, `preview_changed` and `line_loaded`,
    so a slot never reads samples the same call is about to drop."""
    keys = site.keys()
    _load(site, keys[0])
    _load(site, keys[1])
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", 1)
    seen: list[tuple[str, bool]] = []

    def record(name):
        return lambda *_: seen.append((name, site.profiles_for(keys[0]) is None))

    site.preview_changed.connect(record("preview_changed"))
    site.set_preview(keys[2], 0)
    assert seen == [("preview_changed", True)]
    site.line_opened.connect(record("line_opened"))
    site.open_line(keys[3])  # drops keys[1]; keys[0] is already gone
    assert site.profiles_for(keys[1]) is None
    assert seen[-1] == ("line_opened", True)


def test_a_removed_previous_line_no_longer_holds_its_place(site, monkeypatch):
    """Removing the previous working line forgets it: the same file added back
    is an ordinary line, not one still protected under its old key."""
    keys = site.keys()
    line = site.line_for_key(keys[0])
    site.open_line(keys[0])
    site.open_line(keys[1])  # keys[0] is the previous working line
    site.remove_line(keys[0])
    site.add_lines([line])
    assert keys[0] in site.keys()  # noqa: SIM118 -- not a dict
    monkeypatch.setattr(session_module, "LOADED_LINES_BUDGET_BYTES", 1)
    _load(site, keys[1])
    site.set_profiles(keys[0], line.load())  # a load that lands for a line not shown
    assert _loaded(site) == [keys[1]]
