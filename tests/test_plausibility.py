from pathlib import Path

import pytest

import l3_ran_simulator as sim


def test_haversine_zero_distance():
    assert sim.haversine_km(1.0, 1.0, 1.0, 1.0) == pytest.approx(0.0)


def test_haversine_known_latitude_step():
    assert sim.haversine_km(0.0, 0.0, 1.0, 0.0) == pytest.approx(111.2, rel=0.01)


def test_example_files_use_synthetic_coordinate_zone():
    root = Path(__file__).parents[1]
    route = sim.read_table(root / "examples" / "route_example.csv")
    ran = sim.read_table(root / "examples" / "ran_example.csv")
    assert route.height > 10
    assert ran.height == 4
    assert route.select("Latitude").to_series().min() > 1.0
    assert ran.select("Latitude Decimal").to_series().min() > 1.0


def test_known_earfcn_mapping():
    band, frequency_mhz = sim.earfcn_info(1300)
    assert band == 3
    assert frequency_mhz > 1800
