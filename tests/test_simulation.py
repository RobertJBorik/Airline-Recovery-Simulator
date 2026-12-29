import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import Config
from loaders import load_aircraft, load_airports, load_routes
from scheduler import generate_schedule
from simulation import generate_hub_storms, run_simulation


def _build_base(days=3, **config_kwargs):
    cfg = Config(simulation_days=days, **config_kwargs)
    airports = load_airports(str(ROOT / "data" / "airports.json"))
    fleet = load_aircraft(str(ROOT / "data" / "aircraft.json"))
    routes = load_routes(str(ROOT / "data" / "routes.json"))
    generate_schedule(airports, fleet, routes, cfg)
    return cfg, airports, fleet


def _clone_schedule(fleet):
    sim_fleet = copy.deepcopy(fleet)
    schedule = [f for p in sim_fleet.values() for f in p.assigned_flights]
    return sim_fleet, schedule


def test_paired_seed_determinism():
    cfg, airports, fleet = _build_base(days=2)
    f1, s1 = _clone_schedule(fleet)
    f2, s2 = _clone_schedule(fleet)

    m1 = run_simulation(s1, f1, cfg, simulation_seed=12345, airports=airports)
    m2 = run_simulation(s2, f2, cfg, simulation_seed=12345, airports=airports)

    assert m1.summary() == m2.summary()


def test_flight_conservation_and_costs():
    cfg, airports, fleet = _build_base(days=3)
    f1, s1 = _clone_schedule(fleet)
    m = run_simulation(s1, f1, cfg, simulation_seed=99, airports=airports)

    assert m.completed + m.cancelled == m.total_flights
    assert m.total_flights > 0
    assert m.total_operating_cost == m.delay_cost + m.ferry_cost + m.cancellation_cost + m.swap_cost
    for flight in s1:
        assert flight.delay_minutes >= 0
        assert flight.actual_arrival >= flight.actual_departure


def test_hub_storms_are_deterministic_and_increase_weather_delays():
    cfg_clean, airports, fleet = _build_base(days=3, enable_hub_storms=False)
    cfg_storm, _, _ = _build_base(
        days=3, enable_hub_storms=True, hub_storm_probability=0.8
    )

    storms_a = generate_hub_storms(airports, cfg_storm, simulation_seed=7)
    storms_b = generate_hub_storms(airports, cfg_storm, simulation_seed=7)
    assert storms_a == storms_b
    assert len(storms_a) > 0

    f_clean, s_clean = _clone_schedule(fleet)
    f_storm, s_storm = _clone_schedule(fleet)
    m_clean = run_simulation(s_clean, f_clean, cfg_clean, simulation_seed=7, airports=airports)
    m_storm = run_simulation(s_storm, f_storm, cfg_storm, simulation_seed=7, airports=airports)

    assert m_storm.storm_affected_flights > 0
    assert m_storm.weather_delay_minutes >= m_clean.weather_delay_minutes


def test_lognormal_distribution_and_cancellations_preserve_conservation():
    cfg, airports, fleet = _build_base(
        days=3,
        delay_distribution="lognormal",
        enable_hub_storms=True,
        hub_storm_probability=0.7,
        enable_cancellation_recovery=True,
        max_cancel_delay_minutes=120,
    )
    f1, s1 = _clone_schedule(fleet)
    m = run_simulation(s1, f1, cfg, simulation_seed=42, airports=airports)

    assert m.completed + m.cancelled == m.total_flights
    assert m.total_delay_minutes >= 0
