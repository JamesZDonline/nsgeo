"""The session stores each grid's elevation setting and its lines' ground (M20, #216)."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest
from nsgeo.elevation import ElevationSetting, Ground
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.geometry.track import TrackPlacement
from nsgeo.model.survey import Line
from nsgeo.velocity import VelocityModel
from nsgeo_qgis.line_edit import CHANGED_ELSEWHERE, REMOVED, LineEdit
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.slices_engine import SliceEngine
from nsgeo_qgis.slices_plan import NO_TRANSFORM, SourceChoice
from plugin_testing import (
    CARRIED_WALK,
    LAT0,
    LON0,
    M_PER_DEG,
    WALK_N,
    WALK_TPM,
    open_gps,
    synthetic_dzt,
    walked_gps_line,
)
from tests.dzg_data import write_dzg
from tests.synthetic import write_dzt

ON = ElevationSetting(on=True, raster_name="Hill DEM", raster_path="/dems/hill.tif")


def hill(xy: np.ndarray) -> np.ndarray:
    return 100.0 + 0.08 * (xy[:, 0] - 500.0) + 0.05 * (xy[:, 1] - 700.0)


class Rasters:
    """A raster opener over planes, one per raster path; `loaded = False` is a
    project without the DEM."""

    def __init__(self) -> None:
        self.loaded = True
        self.opened: list[str] = []
        self.planes = {ON.raster_path: hill}

    def __call__(self, setting: ElevationSetting):
        self.opened.append(setting.raster_path)
        if not self.loaded:
            return None
        plane = self.planes[setting.raster_path]

        def read(points, crs, fill_m):
            return plane(points), np.zeros(len(points), dtype=bool)

        return read


@pytest.fixture
def rasters(site3):
    found = Rasters()
    site3.session.elevation.set_raster_opener(found)
    return found


def counted(session) -> dict[str, int]:
    """How often each of the session's signals fires from here on."""
    counts = dict.fromkeys(
        ("elevation_changed", "lines_changed", "grids_changed", "dirty_changed"), 0
    )

    def count(name):
        def slot(*_):
            counts[name] += 1

        return slot

    for name in counts:
        getattr(session, name).connect(count(name))
    return counts


def apply(session, wanted):
    seen = {grid_id: session.elevation.setting(grid_id) for grid_id in wanted}
    return session.elevation.apply(wanted, seen)


def expected(session, key: str) -> np.ndarray:
    return hill(session.line_for_key(key).trace_coords(session.site.frames))


def grounds(session) -> dict[str, Ground | None]:
    return {key: session.line_for_key(key).ground for key in session.keys()}  # noqa: SIM118 -- not a dict


def test_applying_stores_the_setting_and_the_ground(site3, rasters):
    session = site3.session
    counts = counted(session)

    outcome = apply(session, {"A": ON})

    assert outcome.changed == ("A",) and outcome.skipped == ()
    assert session.elevation.setting("A") == ON
    assert session.elevation.is_on("A") and not session.elevation.is_on("B")
    for key in site3.keys("A"):
        ground = session.line_for_key(key).ground
        assert np.abs(ground.at_traces() - expected(session, key)).max() < 0.001
    for key in site3.keys("B"):
        assert session.line_for_key(key).ground is None
    assert counts == {
        "elevation_changed": 1,
        "lines_changed": 0,
        "grids_changed": 0,
        "dirty_changed": 1,
    }
    assert session.dirty


def test_applying_the_same_again_changes_nothing(site3, rasters):
    session = site3.session
    apply(session, {"A": ON})
    session.save()
    counts = counted(session)

    outcome = apply(session, {"A": ON})

    assert outcome.changed == ()
    assert not session.dirty and counts["elevation_changed"] == 0


def test_the_ground_in_memory_is_the_one_a_reopened_site_has(site3, rasters):
    session = site3.session
    apply(session, {"A": ON})
    session.save()
    before = {key: session.elevation.ground(key) for key in site3.keys("A")}

    reopened = SiteSession()
    reopened.open_site(site3.json_path)

    for key, ground in before.items():
        assert reopened.elevation.state(key) == "on"
        assert np.array_equal(reopened.elevation.ground(key), ground)


def test_state_and_ground(site3, rasters):
    session = site3.session
    key = site3.keys("A")[0]
    elevation = session.elevation
    assert (elevation.state(key), elevation.ground(key)) == ("off", None)

    apply(session, {"A": ON})
    assert elevation.state(key) == "on" and elevation.ground(key) is not None

    apply(session, {"A": dataclasses.replace(ON, on=False)})
    assert (elevation.state(key), elevation.ground(key)) == ("off", None)

    rasters.planes["/dems/empty.tif"] = lambda xy: np.full(len(xy), np.nan)
    apply(session, {"A": dataclasses.replace(ON, raster_path="/dems/empty.tif")})
    assert (elevation.state(key), elevation.ground(key)) == ("none", None)

    # Another source chosen with its raster missing: the stored ground is not its own.
    apply(session, {"A": ON})
    rasters.loaded = False
    apply(session, {"A": dataclasses.replace(ON, raster_path="/dems/other.tif")})
    assert (elevation.state(key), elevation.ground(key)) == ("moved", None)


def test_turning_off_keeps_everything_and_on_again_needs_no_raster(site3, rasters):
    session = site3.session
    key = site3.keys("A")[0]
    apply(session, {"A": ON})
    ground = session.elevation.ground(key)
    rasters.loaded = False

    apply(session, {"A": dataclasses.replace(ON, on=False)})
    assert session.elevation.setting("A") == dataclasses.replace(ON, on=False)
    assert session.line_for_key(key).ground is not None
    apply(session, {"A": ON})

    assert np.array_equal(session.elevation.ground(key), ground)


def test_a_grid_changed_elsewhere_is_skipped(site3, rasters):
    session = site3.session
    apply(session, {"A": ON})
    other = dataclasses.replace(ON, datum="NAVD88 height")

    outcome = session.elevation.apply(
        {"A": other, "B": ON, "gone": ON}, {"A": None, "B": None, "gone": None}
    )

    assert outcome.changed == ("B",)
    assert [(s.key, s.reason) for s in outcome.skipped] == [
        ("A", CHANGED_ELSEWHERE),
        ("gone", REMOVED),
    ]
    assert session.elevation.setting("A") == ON


def test_a_failed_read_leaves_the_site_as_it_was(site3, rasters):
    session = site3.session

    def broken(points):
        raise RuntimeError("the file is gone")

    rasters.planes["/dems/broken.tif"] = broken
    session.save()

    with pytest.raises(RuntimeError):
        apply(session, {"A": ON, "B": dataclasses.replace(ON, raster_path="/dems/broken.tif")})

    assert session.elevation.setting("A") is None
    assert set(grounds(session).values()) == {None}
    assert not session.dirty


def test_read_takes_the_placements_as_a_table_holds_them(site3, rasters):
    session = site3.session
    first, second = site3.keys("A")[:2]
    seen = session.line_for_key(first).placement
    moved = dataclasses.replace(seen, offset=seen.offset + 1.0)
    gone = dataclasses.replace(session.line_for_key(second).placement, grid_id="B")

    reads = session.elevation.read("A", ON, {first: moved, second: gone})

    assert set(reads) == set(site3.keys("A")) - {second}
    at = dataclasses.replace(session.line_for_key(first), placement=moved)
    assert np.abs(reads[first].values - hill(at.trace_coords(session.site.frames))).max() < 1e-9
    assert set(grounds(session).values()) == {None}
    rasters.loaded = False
    assert session.elevation.read("A", ON) is None


def test_put_back_restores_settings_and_grounds(site3, rasters):
    session = site3.session
    apply(session, {"A": ON})
    session.save()
    settings = {g: session.elevation.setting(g) for g in ("A", "B")}
    before = grounds(session)
    rasters.planes["/dems/flat.tif"] = lambda xy: np.full(len(xy), 7.0)
    flat = dataclasses.replace(ON, raster_path="/dems/flat.tif")
    done = apply(session, {"A": flat, "B": flat})
    rasters.loaded = False  # the stored records are enough to put back

    back = session.elevation.put_back(done)

    assert sorted(back.changed) == ["A", "B"] and back.skipped == ()
    assert {g: session.elevation.setting(g) for g in ("A", "B")} == settings
    assert grounds(session) == before


def test_put_back_reads_a_moved_line_again_and_skips_a_changed_grid(site3, rasters):
    session = site3.session
    apply(session, {"A": ON})
    rasters.planes["/dems/flat.tif"] = lambda xy: np.full(len(xy), 7.0)
    flat = dataclasses.replace(ON, raster_path="/dems/flat.tif")
    done = apply(session, {"A": flat, "B": flat})
    moved = site3.keys("A")[0]
    seen = session.line_for_key(moved).placement
    session.edit_lines([LineEdit(moved, seen=seen, offset=seen.offset + 0.5)])
    apply(session, {"B": ON})  # elsewhere, after the Apply that is being put back

    back = session.elevation.put_back(done)

    assert back.changed == ("A",)
    assert [(s.key, s.reason) for s in back.skipped] == [("B", CHANGED_ELSEWHERE)]
    assert session.elevation.setting("B") == ON
    assert session.elevation.state(moved) == "on"
    assert np.abs(session.elevation.ground(moved) - expected(session, moved)).max() < 0.001


def test_put_back_restores_even_when_the_raster_cannot_be_read(site3, rasters):
    session = site3.session
    apply(session, {"A": ON})
    before = grounds(session)
    rasters.planes["/dems/flat.tif"] = lambda xy: np.full(len(xy), 7.0)
    done = apply(session, {"A": dataclasses.replace(ON, raster_path="/dems/flat.tif")})
    moved = site3.keys("A")[0]
    seen = session.line_for_key(moved).placement

    def broken(points):
        raise RuntimeError("the file is gone")

    rasters.planes[ON.raster_path] = broken
    session.edit_lines([LineEdit(moved, seen=seen, offset=seen.offset + 0.5)])

    back = session.elevation.put_back(done)

    assert back.changed == ("A",)
    assert session.elevation.setting("A") == ON
    # The old record, which its stamp leaves out until it can be read again.
    assert grounds(session) == before
    assert session.elevation.state(moved) == "moved"


def test_ticking_rebuilds_no_cube(site3, rasters):
    session = site3.session
    errors: list[str] = []
    engine = SliceEngine(session, on_error=errors.append)
    try:
        engine.set_source(SourceChoice("A", "p", NO_TRANSFORM, site3.keys("A")))
        assert engine.wait_for_preparation(20_000), errors
        cube, generation = engine._cube, engine.preparation_generation

        apply(session, {"A": ON})

        assert not engine.is_running
        assert engine.preparation_generation == generation
        assert engine._cube is cube
    finally:
        engine.dispose()


def test_elevation_at(site3, rasters):
    session = site3.session
    key = site3.keys("A")[0]
    elevation = session.elevation
    assert elevation.elevation_at(key, 10, 20.0) is None
    apply(session, {"A": ON})
    session.apply_grid_velocity("A", VelocityModel.constant(0.1), None)

    assert elevation.elevation_at(key, 10, 20.0) == pytest.approx(elevation.ground(key)[10] - 1.0)
    assert elevation.elevation_at(key, 60, 20.0) is None
    assert elevation.elevation_at(key, -1, 20.0) is None
    rasters.planes["/dems/half.tif"] = lambda xy: np.where(xy[:, 1] < 703.0, hill(xy), np.nan)
    apply(session, {"A": dataclasses.replace(ON, raster_path="/dems/half.tif")})
    assert elevation.elevation_at(key, 55, 20.0) is None


def test_velocity_problem(site3, rasters, tmp_path):
    session = site3.session
    assert session.elevation.velocity_problem("A") == ""
    session.add_grid(Grid("D", (520.0, 700.0), 0.0, 6.0, 6.0, "EPSG:32616", 1.5))
    assert session.elevation.velocity_problem("D") == ""  # no lines yet
    path = tmp_path / "FILE__009.DZT"
    write_dzt(path, np.ones((512, 60), dtype=np.int32), traces_per_metre=10.0, epsr=0.0)
    session.add_lines([Line.open(path, GridPlacement("D", "y", 1.0, 0.0, 1, "L09"))])

    assert "set the grid's velocity" in session.elevation.velocity_problem("D")

    session.apply_grid_velocity("D", VelocityModel.constant(0.1), None)
    assert session.elevation.velocity_problem("D") == ""


def test_a_mag_grid_is_refused(site3, rasters):
    session = site3.session
    session.add_grid(Grid("M", (520.0, 700.0), 0.0, 4.0, 4.0, "EPSG:32616", 0.5, instrument="mag"))

    with pytest.raises(ValueError, match="magnetometer"):
        apply(session, {"A": ON, "M": ON})
    with pytest.raises(ValueError, match="magnetometer"):
        session.elevation.read("M", ON)

    assert session.elevation.setting("A") is None


# ---- the ground follows a line that moves (M20 Task 9) ------------------------

GPS_CRS = "EPSG:32632"
OTHER = dataclasses.replace(ON, raster_name="Other DEM", raster_path="/dems/other.tif")


class Moving:
    """A site with a tape line each way and a GPS line with a carry on grid A, which
    is ticked. B is ticked on the same raster, D on another, C not at all. `near`
    is where the GPS line starts, which the grids are laid around."""

    def __init__(self, tmp_path) -> None:
        self.raw = tmp_path / "raw"
        walk = walked_gps_line(
            self.raw,
            "G.DZT",
            CARRIED_WALK,
            n_traces=WALK_N,
            traces_per_metre=WALK_TPM,
            grid_id="A",
        )
        gx, gy = walk.trace_coords({})[0]
        self.near = (float(gx), float(gy))
        self.rasters = Rasters()
        self.rasters.planes = {ON.raster_path: self.plane, OTHER.raster_path: self.other_plane}
        self.session = session = SiteSession()
        session.elevation.set_raster_opener(self.rasters)
        session.new_site(tmp_path)
        for grid_id, east in (("A", -3.0), ("B", 10.0), ("C", 20.0), ("D", 30.0)):
            origin = (gx + east, gy - 1.0)
            session.add_grid(Grid(grid_id, origin, 0.0, 8.0, 8.0, GPS_CRS, 1.5))
        forward = self.tape("L01", offset=1.0, start=0.5, direction=1)
        backward = self.tape("L02", offset=5.0, start=6.5, direction=-1)
        session.add_lines([forward, backward, walk])
        self.forward, self.backward, self.gps = (
            session.line_key(line) for line in (forward, backward, walk)
        )
        apply(session, {"A": ON, "B": ON, "D": OTHER})
        session.save()
        self.notices: list[str] = []
        session.elevation_notice.connect(self.notices.append)
        self.rasters.opened.clear()

    def tape(self, label: str, *, offset: float, start: float, direction: int, grid="A") -> Line:
        path = synthetic_dzt(self.raw, f"{label}.DZT", n_traces=60, traces_per_metre=10.0)
        return Line.open(path, GridPlacement(grid, "y", offset, start, direction, label))

    def plane(self, xy: np.ndarray) -> np.ndarray:
        return 100.0 + 0.08 * (xy[:, 0] - self.near[0]) + 0.05 * (xy[:, 1] - self.near[1])

    def other_plane(self, xy: np.ndarray) -> np.ndarray:
        return self.plane(xy) + 100.0

    def wanted(self, key: str) -> np.ndarray:
        line = self.session.line_for_key(key)
        return self.plane(line.trace_coords(self.session.site.frames))

    def edit(self, key: str, **changes) -> None:
        seen = self.session.line_for_key(key).placement
        self.session.edit_lines([LineEdit(key, seen=seen, **changes)])

    def reopen_without_the_raster(self) -> None:
        self.rasters.loaded = False
        self.session.open_site(self.session.json_path)
        self.notices.clear()


@pytest.fixture
def moving(qgis_app, tmp_path):
    return Moving(tmp_path)


def _offset(m: Moving):
    m.edit(m.forward, offset=1.6)
    return [m.forward]


def _flip(m: Moving):
    seen = m.session.line_for_key(m.forward).placement
    flipped = LineEdit(m.forward, seen=seen).flipped(m.session.site.frames)
    m.session.edit_lines([flipped])
    return [m.forward]


def _scale(m: Moving):
    m.edit(m.forward, scale=1.1)
    return [m.forward]


def _destagger(m: Moving):
    m.edit(m.forward, travel_shift=0.4)
    return [m.forward]


def _new_origin(m: Moving):
    grid = m.session.grid("A")
    origin = (grid.origin[0] + 0.5, grid.origin[1] + 0.5)
    m.session.replace_grid(dataclasses.replace(grid, origin=origin))
    return [m.forward, m.backward]  # the GPS line stays on its track


def _new_azimuth(m: Moving):
    m.session.replace_grid(dataclasses.replace(m.session.grid("A"), azimuth=10.0))
    return [m.forward, m.backward]


def _new_length(m: Moving):
    m.session.replace_grid(dataclasses.replace(m.session.grid("A"), size_y=9.0))
    return [m.backward]  # it starts from the far edge


def _move_lines(m: Moving):
    m.session.move_lines([m.forward], "B")
    return [m.forward]


def _travel_shift(m: Moving):
    m.session.line_corrections.set_travel_shift([m.gps], 0.4)
    return [m.gps]


def _not_a_carry(m: Moving):
    (carry,) = m.session.line_for_key(m.gps).carries()
    m.session.line_corrections.set_not_a_carry(m.gps, carry.first, carry.last, True)
    return [m.gps]


def _add_lines(m: Moving):
    line = m.tape("L03", offset=3.0, start=0.5, direction=1)
    m.session.add_lines([line])
    return [m.session.line_key(line)]


ROUTES = [
    _offset,
    _flip,
    _scale,
    _destagger,
    _new_origin,
    _new_azimuth,
    _new_length,
    _move_lines,
    _travel_shift,
    _not_a_carry,
    _add_lines,
]


@pytest.mark.parametrize("route", ROUTES)
def test_the_ground_is_read_again_in_the_same_step(moving, route):
    session = moving.session
    seen: list[dict] = []

    def look() -> None:
        found = {}
        for key in session.keys():  # noqa: SIM118 -- not a dict
            found[key] = (session.elevation.state(key), session.elevation.ground(key))
        seen.append(found)

    session.lines_changed.connect(look)

    moved = route(moving)

    assert len(seen) == 1 and moving.notices == []
    for key in moved:
        state, ground = seen[0][key]
        assert state == "on"
        assert np.abs(ground - moving.wanted(key)).max() < 0.001


@pytest.mark.parametrize("route", ROUTES)
def test_without_the_raster_a_moved_line_is_left_out(moving, route):
    session = moving.session
    moving.reopen_without_the_raster()

    moved = route(moving)

    new = route is _add_lines  # never read, so there is nothing that could have moved
    for key in session.keys():  # noqa: SIM118 -- not a dict
        state = ("none" if new else "moved") if key in moved else "on"
        assert session.elevation.state(key) == state, key
    names = ", ".join(session.line_for_key(key).placement.label or "G" for key in moved)
    noun = "line" if new else "moved line"
    plural, they = ("s", "they are") if len(moved) > 1 else ("", "it is")
    assert moving.notices == [
        f"Load Hill DEM to read the ground of {len(moved)} {noun}{plural} ({names}); "
        f"until then {they} left out of the elevation view."
    ]


def test_the_notice_for_one_moved_line(moving):
    moving.reopen_without_the_raster()

    moving.edit(moving.forward, offset=1.6)

    assert moving.notices == [
        "Load Hill DEM to read the ground of 1 moved line (L01); "
        "until then it is left out of the elevation view."
    ]


def test_moving_back_makes_the_ground_valid_again(moving):
    session = moving.session
    before = session.elevation.ground(moving.forward)
    moving.reopen_without_the_raster()
    moving.edit(moving.forward, offset=1.6)
    moving.notices.clear()

    moving.edit(moving.forward, offset=1.0)

    assert session.elevation.state(moving.forward) == "on"
    assert np.array_equal(session.elevation.ground(moving.forward), before)
    assert moving.notices == []


def test_a_raster_that_cannot_be_read_does_not_stop_the_move(moving):
    session = moving.session
    changed: list[int] = []
    session.lines_changed.connect(lambda: changed.append(1))

    def broken(points):
        raise RuntimeError("the file is gone")

    moving.rasters.planes[ON.raster_path] = broken

    moving.edit(moving.forward, offset=1.6)

    assert changed == [1]
    assert session.elevation.state(moving.forward) == "moved"
    assert moving.notices == [
        "Could not read Hill DEM (the file is gone), so 1 moved line (L01) is left out "
        "of the elevation view."
    ]


def test_moving_onto_an_unticked_grid_and_onto_one_with_another_source(moving):
    session = moving.session

    session.move_lines([moving.forward], "C")
    assert session.elevation.state(moving.forward) == "off"
    assert moving.rasters.opened == [] and moving.notices == []

    session.move_lines([moving.forward], "D")
    assert session.elevation.state(moving.forward) == "on"
    ground = session.elevation.ground(moving.forward)
    assert np.abs(ground - moving.wanted(moving.forward) - 100.0).max() < 0.001
    assert moving.rasters.opened == [OTHER.raster_path]


def test_an_unticked_grid_reads_nothing(moving):
    session = moving.session
    session.move_lines([moving.forward], "C")
    moving.rasters.opened.clear()

    moving.edit(moving.forward, offset=2.0)
    session.apply_grid_velocity("A", VelocityModel.constant(0.09), None)

    assert moving.rasters.opened == []


def _walked_north(raw, name: str, east_m: float, alt_m: float, grid_id: str) -> Line:
    """A GPS line with a fix every metre for 6 m, `east_m` east of the made-up place."""
    path = synthetic_dzt(raw, name, n_traces=61, traces_per_metre=10.0)
    lon = LON0 + east_m / (M_PER_DEG * np.cos(np.radians(LAT0)))
    track = [(10 * m, LAT0 + m / M_PER_DEG, lon, 4) for m in range(7)]
    write_dzg(path.with_suffix(".DZG"), track, alt_m=alt_m)
    return open_gps(path, grid_id=grid_id)


class GpsGrid:
    """Grid E, ticked on GPS altitude, with a tape line 0.5 m from a GPS line at
    120 m and 1.5 m from one at 121 m; F is an unticked grid beside it."""

    def __init__(self, tmp_path) -> None:
        raw = tmp_path / "raw"
        near = _walked_north(raw, "G1.DZT", 0.0, 120.0, "E")
        far = _walked_north(raw, "G2.DZT", 2.0, 121.0, "E")
        assert isinstance(near.placement, TrackPlacement)
        gx, gy = near.trace_coords({})[0]
        self.session = session = SiteSession()
        self.rasters = Rasters()
        session.elevation.set_raster_opener(self.rasters)
        session.new_site(tmp_path)
        for grid_id, east in (("E", -0.5), ("F", 10.0)):
            session.add_grid(Grid(grid_id, (gx + east, gy), 0.0, 8.0, 8.0, GPS_CRS, 1.5))
        path = synthetic_dzt(raw, "T.DZT", n_traces=50, traces_per_metre=10.0)
        tape = Line.open(path, GridPlacement("E", "y", 1.0, 0.0, 1, "T"))
        session.add_lines([near, far, tape])
        self.near, self.far, self.tape = (session.line_key(x) for x in (near, far, tape))
        apply(session, {"E": ElevationSetting(on=True, source="gps")})
        self.notices: list[str] = []
        session.elevation_notice.connect(self.notices.append)
        assert self.tape_ground() == pytest.approx(np.full(50, 120.0), abs=0.001)

    def tape_ground(self) -> np.ndarray | None:
        return self.session.elevation.ground(self.tape)


@pytest.fixture
def gps_grid(qgis_app, tmp_path):
    return GpsGrid(tmp_path)


def test_a_gps_grid_needs_no_raster(gps_grid):
    gps_grid.session.move_lines([gps_grid.near], "F")

    assert gps_grid.tape_ground() == pytest.approx(np.full(50, 121.0), abs=0.001)
    assert gps_grid.rasters.opened == [] and gps_grid.notices == []


def test_removing_a_gps_line_reads_the_ones_it_filled_again(gps_grid):
    session = gps_grid.session
    seen = []
    session.lines_changed.connect(lambda: seen.append(gps_grid.tape_ground()))

    session.remove_line(gps_grid.near)

    assert len(seen) == 1
    assert seen[0] == pytest.approx(np.full(50, 121.0), abs=0.001)
    session.remove_line(gps_grid.far)
    assert session.elevation.state(gps_grid.tape) == "none"
    assert gps_grid.rasters.opened == [] and gps_grid.notices == []


@pytest.mark.parametrize("leave", ["moved", "removed"])
def test_put_back_on_gps_reads_the_lines_a_gone_one_filled_again(gps_grid, leave):
    session = gps_grid.session
    done = apply(session, {"E": ON})
    if leave == "moved":
        session.move_lines([gps_grid.near], "F")
    else:
        session.remove_line(gps_grid.near)

    session.elevation.put_back(done)

    assert session.elevation.setting("E").source == "gps"
    assert gps_grid.tape_ground() == pytest.approx(np.full(50, 121.0), abs=0.001)


def test_put_back_reads_a_line_that_joined_since(moving):
    session = moving.session
    done = apply(session, {"A": OTHER})
    (added,) = _add_lines(moving)

    session.elevation.put_back(done)

    assert session.elevation.state(added) == "on"
    assert np.abs(session.elevation.ground(added) - moving.wanted(added)).max() < 0.001


def test_put_back_reads_a_moved_line_whose_ground_the_apply_left(moving):
    session = moving.session
    moving.rasters.loaded = False
    done = apply(session, {"A": OTHER})
    moving.rasters.loaded = True
    moving.edit(moving.forward, offset=1.6)

    session.elevation.put_back(done)

    assert session.elevation.state(moving.forward) == "on"
    ground = session.elevation.ground(moving.forward)
    assert np.abs(ground - moving.wanted(moving.forward)).max() < 0.001
