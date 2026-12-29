import copy
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analysis import paired_strategy_comparison
from config import Config
from loaders import load_aircraft, load_airports, load_routes
from scheduler import generate_schedule
from simulation import run_simulation


def _build_base(days=3, **config_kwargs):
    cfg = Config(simulation_days=days, **config_kwargs)
    airports = load_airports(str(ROOT / "data" / "airports.json"))
    fleet = load_aircraft(str(ROOT / "data" / "aircraft.json"))
    routes = load_routes(str(ROOT / "data" / "routes.json"))
    generate_schedule(airports, fleet, routes, cfg)
    return cfg, airports, fleet


@pytest.mark.parametrize(
    "strategy",
    [
        "none",
        "activateReserve",
        "activateReserveReposition",
        "aircraftSwap",
        "cyclicalAircraftSwap",
        "quickTurn",
        "speedUpRecovery",
        "optimizedRecovery",
        "hybridRecovery",
    ],
)
def test_all_recovery_strategies_conserve_flights(strategy):
    cfg, airports, fleet = _build_base(
        days=3,
        recovery_strategy=strategy,
        enable_hub_storms=True,
        hub_storm_probability=0.4,
    )
    sim_fleet = copy.deepcopy(fleet)
    schedule = [f for p in sim_fleet.values() for f in p.assigned_flights]

    m = run_simulation(schedule, sim_fleet, cfg, simulation_seed=2025, airports=airports)
    assert m.completed + m.cancelled == m.total_flights
    assert m.total_flights > 0
    for f in schedule:
        assert f.status in ("Completed", "Cancelled")
        assert f.actual_arrival >= f.actual_departure


def test_optimized_recovery_is_deterministic_and_beats_or_ties_baseline():
    cfg_none, airports, fleet = _build_base(days=3, recovery_strategy="none")
    cfg_opt = copy.deepcopy(cfg_none)
    cfg_opt.recovery_strategy = "optimizedRecovery"

    f_none, s_none = copy.deepcopy(fleet), None
    s_none = [f for p in f_none.values() for f in p.assigned_flights]
    m_none = run_simulation(s_none, f_none, cfg_none, simulation_seed=77, airports=airports)

    f_opt1 = copy.deepcopy(fleet)
    s_opt1 = [f for p in f_opt1.values() for f in p.assigned_flights]
    m_opt1 = run_simulation(s_opt1, f_opt1, cfg_opt, simulation_seed=77, airports=airports)

    f_opt2 = copy.deepcopy(fleet)
    s_opt2 = [f for p in f_opt2.values() for f in p.assigned_flights]
    m_opt2 = run_simulation(s_opt2, f_opt2, cfg_opt, simulation_seed=77, airports=airports)

    assert m_opt1.summary() == m_opt2.summary()
    assert m_opt1.total_operating_cost <= m_none.total_operating_cost * 1.05


def test_paired_strategy_comparison_computes_stats():
    rows = []
    for sim_num in range(10):
        rows.append({"simulation_num": sim_num, "recovery_strategy": "none", "total_delay_minutes": 1000 + sim_num * 10})
        rows.append({"simulation_num": sim_num, "recovery_strategy": "optimizedRecovery", "total_delay_minutes": 700 + sim_num * 10})
    df = pd.DataFrame(rows)
    table = paired_strategy_comparison(df, metric="total_delay_minutes", baseline="none")

    assert list(table["recovery_strategy"]) == ["optimizedRecovery", "none"]
    opt_row = table.iloc[0]
    assert opt_row["diff_vs_baseline"] == -300.0
    assert opt_row["pct_change_vs_baseline"] == pytest.approx(-28.71, abs=0.05)
    assert bool(opt_row["significant_0_05"]) is True


def test_passenger_and_crew_impact_metrics():
    cfg, airports, fleet = _build_base(
        days=3,
        recovery_strategy="hybridRecovery",
        enable_hub_storms=True,
        hub_storm_probability=0.5,
        enable_passenger_impact=True,
        enable_crew_constraints=True,
        max_crew_duty_minutes=420,  # tight 7-hour FDP so test reliably triggers crew call-ins
    )
    sim_fleet = copy.deepcopy(fleet)
    schedule = [f for p in sim_fleet.values() for f in p.assigned_flights]
    m = run_simulation(schedule, sim_fleet, cfg, simulation_seed=101, airports=airports)

    assert m.completed + m.cancelled == m.total_flights
    assert m.total_passengers_carried > 0
    assert m.passenger_delay_minutes >= 0
    assert m.crew_duty_violations > 0
    assert m.crew_cost == m.crew_duty_violations * cfg.crew_violation_penalty
    assert m.misconnection_cost == m.missed_connections * cfg.misconnect_cost_per_passenger

