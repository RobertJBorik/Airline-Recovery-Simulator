import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from copilot.tools import answer_query


def _sample_results():
    rows = []
    for i in range(5):
        rows.append(
            {
                "simulation_num": i,
                "recovery_strategy": "none",
                "total_delay_minutes": 1000 + i * 20,
                "total_operating_cost": 75000 + i * 1500,
                "weather_delay": 300,
                "propagated_delay": 600,
                "storm_affected_flights": 12,
            }
        )
        rows.append(
            {
                "simulation_num": i,
                "recovery_strategy": "optimizedRecovery",
                "total_delay_minutes": 650 + i * 20,
                "total_operating_cost": 52000 + i * 1500,
                "weather_delay": 300,
                "propagated_delay": 250,
                "storm_affected_flights": 12,
            }
        )
    return pd.DataFrame(rows)


def test_copilot_delay_query():
    res = answer_query("Which strategy wins overall?", _sample_results(), ROOT)
    assert res["tool_used"] == "compare_strategies"
    assert "optimizedRecovery" in res["answer"]


def test_copilot_cost_query():
    res = answer_query("Which strategy is cheapest by cost?", _sample_results(), ROOT)
    assert res["tool_used"] == "compare_strategies"
    assert "total_operating_cost" in res["answer"]


def test_copilot_storm_query():
    res = answer_query("Summarize the storm impact", _sample_results(), ROOT)
    assert res["tool_used"] == "get_storm_impact"
    assert "24" in res["answer"] or "120" in res["answer"]
