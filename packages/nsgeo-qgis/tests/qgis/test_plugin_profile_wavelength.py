"""The wavelength beside the profile's velocity, from the line's own spectrum (#315).

The lines are two sines that sit exactly on spectrum rows, so the measured
frequency is known: F1 (row 66, 297.7 MHz) is the stronger, and a 450-750 MHz
bandpass leaves F2 (row 133, 599.8 MHz) as the peak.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
import pytest
from nsgeo.geometry.grid import Grid
from nsgeo.geometry.placement import GridPlacement
from nsgeo.model.survey import Line
from nsgeo.processing import build_step
from nsgeo.velocity import VelocityModel
from nsgeo_qgis.session import SiteSession
from nsgeo_qgis.ui import profile_dock
from nsgeo_qgis.ui.profile_dock import VELOCITY_CHOICE_TIP, ProfileDock
from tests.synthetic import write_dzt

GRID = Grid(
    "A", (500.0, 700.0), 12.0, 5.0, 11.0, "EPSG:32616", 0.5, velocity=VelocityModel.constant(0.08)
)
RANGE_NS = 110.864  # write_dzt's default
N_SAMPLES = 512
DF_MHZ = 1000.0 / (1024 * RANGE_NS / N_SAMPLES)
F1_MHZ = 66 * DF_MHZ
F2_MHZ = 133 * DF_MHZ

AT_F1 = "v = 0.080 m/ns · λ 0.27 m (Grid A)"
AT_F2 = "v = 0.080 m/ns · λ 0.13 m (Grid A)"
NO_LAMBDA = "v = 0.080 m/ns (Grid A)"


def _sines_dzt(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    t_s = np.arange(N_SAMPLES) * (RANGE_NS / N_SAMPLES) * 1e-9
    trace = np.sin(2 * np.pi * F1_MHZ * 1e6 * t_s) + 0.4 * np.sin(2 * np.pi * F2_MHZ * 1e6 * t_s)
    data = np.repeat((trace * 1e6)[:, None], 240, axis=1).astype(np.int32)
    path = folder / name
    write_dzt(path, data)
    return path


@pytest.fixture
def sines(qgis_app, tmp_path):
    session = SiteSession()
    dock = ProfileDock(session)
    dock.resize(1600, 360)
    dock.show()
    session.new_site(tmp_path)
    session.add_grid(GRID)
    line = Line.open(
        _sines_dzt(tmp_path / "raw", "FILE__001.DZT"),
        GridPlacement("A", "y", 0.0, 0.0, -1, "FILE__001"),
    )
    session.add_lines([line])
    key = session.keys()[0]
    session.open_line(key)
    yield session, dock, key, line
    # Torn down as test_plugin_profile_dock.py's `opened` is, for the same reason.
    dock.hide()
    dock.deleteLater()


def test_the_wavelength_appears_once_samples_arrive(sines):
    session, dock, key, line = sines
    assert dock.velocity_label.text() == NO_LAMBDA
    session.set_profiles(key, line.load())
    assert dock.velocity_label.text() == AT_F1
    assert dock.velocity_label.toolTip() == (
        f"{AT_F1}\n"
        "Dominant frequency 298 MHz (whole line, before gain). "
        "Smallest you can resolve ≈ λ/2 = 0.13 m\n"
        f"{VELOCITY_CHOICE_TIP}"
    )


def test_rdp_keeps_the_wavelength_in_metres(sines):
    session, dock, key, line = sines
    session.set_profiles(key, line.load())
    dock._set_velocity_quantity("rdp")
    assert dock.velocity_label.text() == "RDP = 14.0 · λ 0.27 m (Grid A)"


def test_a_new_grid_velocity_rescales_the_wavelength(sines):
    session, dock, key, line = sines
    session.set_profiles(key, line.load())
    session.replace_grid(dataclasses.replace(GRID, velocity=VelocityModel.constant(0.1)))
    # 1000 * 0.1 / 297.7 MHz = 0.336 m; the frequency is the line's, so it stays.
    assert dock.velocity_label.text() == "v = 0.100 m/ns · λ 0.34 m (Grid A)"
    assert "Dominant frequency 298 MHz" in dock.velocity_label.toolTip()


def test_a_bandpass_moves_the_wavelength(sines):
    session, dock, key, line = sines
    session.set_profiles(key, line.load())
    session.append_step(key, build_step("bandpass", low_mhz=450.0, high_mhz=750.0))
    assert dock.velocity_label.text() == AT_F2
    assert "Dominant frequency 600 MHz" in dock.velocity_label.toolTip()
    assert "λ/2 = 0.07 m" in dock.velocity_label.toolTip()


def test_agc_after_the_bandpass_leaves_it_alone(sines):
    session, dock, key, line = sines
    session.set_profiles(key, line.load())
    session.append_step(key, build_step("bandpass", low_mhz=450.0, high_mhz=750.0))
    session.append_step(key, build_step("gain_agc", window_ns=20.0))
    assert dock.velocity_label.text() == AT_F2


def test_editing_a_gain_step_does_not_measure_again(sines, monkeypatch):
    """A gain-curve drag sends stack_changed many times a second; the data
    before the gain is the same object each time, so it is measured once."""
    session, dock, key, line = sines
    session.set_profiles(key, line.load())
    session.append_step(key, build_step("gain_curve", points=[[0.0, 0.0], [50.0, 20.0]]))
    calls = []
    real = profile_dock.dominant_frequency_mhz

    def counting(rg):
        calls.append(rg)
        return real(rg)

    monkeypatch.setattr(profile_dock, "dominant_frequency_mhz", counting)
    session.replace_step(key, 0, build_step("gain_curve", points=[[0.0, 0.0], [50.0, 30.0]]))
    assert calls == []
    assert dock.velocity_label.text() == AT_F1


def test_a_step_that_refuses_before_gain_leaves_no_wavelength(sines, monkeypatch):
    session, dock, key, line = sines
    session.set_profiles(key, line.load())
    logged = []
    monkeypatch.setattr(profile_dock, "_log", lambda message, *a, **k: logged.append(message))
    # 5000 MHz is past this record's Nyquist (about 2309 MHz).
    session.append_step(key, build_step("bandpass", low_mhz=100.0, high_mhz=5000.0))
    assert dock.velocity_label.text() == NO_LAMBDA
    assert not [m for m in logged if "wavelength" in m]


def test_no_velocity_means_no_wavelength(sines, monkeypatch):
    session, dock, key, line = sines
    session.set_profiles(key, line.load())

    def no_velocity(k):
        raise KeyError("no velocity")

    monkeypatch.setattr(session, "resolved_velocity", no_velocity)
    dock._refresh_velocity()
    assert dock.velocity_label.text() == "" and dock.velocity_label.toolTip() == ""
    # A later stack change must not bring a λ back on its own.
    session.append_step(key, build_step("dewow", window_ns=4.0))
    assert dock.velocity_label.text() == "" and dock.velocity_label.toolTip() == ""


def test_a_previewed_line_shows_its_wavelength_and_plants_no_stack(sines):
    session, dock, key, line = sines
    line2 = Line.open(
        _sines_dzt(session.root / "raw", "FILE__002.DZT"),
        GridPlacement("A", "y", 0.5, 0.0, 1, "FILE__002"),
    )
    session.add_lines([line2])
    key2 = next(k for k in session.keys() if k != key)  # noqa: SIM118 -- SiteSession.keys(), not a dict
    session.set_preview(key2, 3)
    session.set_profiles(key2, line2.load())
    assert dock.velocity_label.text() == AT_F1
    assert key2 not in session.site.stacks


def test_the_working_line_gets_its_own_wavelength_back_after_a_preview(sines):
    """The working line is bandpassed to F2 and the previewed one is raw (F1), so
    the two λ differ and the label must swap there and back."""
    session, dock, key, line = sines
    session.set_profiles(key, line.load())
    session.append_step(key, build_step("bandpass", low_mhz=450.0, high_mhz=750.0))
    line2 = Line.open(
        _sines_dzt(session.root / "raw", "FILE__002.DZT"),
        GridPlacement("A", "y", 0.5, 0.0, 1, "FILE__002"),
    )
    session.add_lines([line2])
    key2 = next(k for k in session.keys() if k != key)  # noqa: SIM118 -- SiteSession.keys(), not a dict
    session.set_preview(key2, 3)
    session.set_profiles(key2, line2.load())
    assert dock.velocity_label.text() == AT_F1
    session.clear_preview()
    assert dock.velocity_label.text() == AT_F2
