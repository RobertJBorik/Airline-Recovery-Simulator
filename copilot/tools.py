"""Grounded operational analysis tools for the Airline Recovery Ops Copilot.

Every numeric answer is computed directly from the simulator, statistical tests,
or saved ML evaluation artifacts—no hallucinated numbers.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pandas as pd

from analysis import paired_strategy_comparison
from config import Config
from loaders import load_aircraft, load_airports, load_routes
from scheduler import generate_schedule
from simulation import run_simulation


DEFAULT_STRATEGIES = (
    "none",
    "activateReserve",
    "activateReserveReposition",
    "aircraftSwap",
    "cyclicalAircraftSwap",
    "optimizedRecovery",
)


def compare_strategies_tool(
    results_df: pd.DataFrame,
    metric: str = "total_delay_minutes",
    baseline: str = "none",
) -> dict:
    """Compute paired statistical comparison across strategies in results_df."""
    table = paired_strategy_comparison(results_df, metric=metric, baseline=baseline)
    if table.empty:
        return {"tool": "compare_strategies", "error": "No simulation results available."}
    winner = table.iloc[0].to_dict()
    return {
        "tool": "compare_strategies",
        "metric": metric,
        "baseline": baseline,
        "winner": winner,
        "table": table.to_dict(orient="records"),
    }


def run_scenario_tool(
    root: Path | str,
    days: int = 3,
    runs: int = 3,
    enable_hub_storms: bool = False,
    enable_cancellations: bool = False,
    delay_distribution: str = "uniform",
    strategies: tuple[str, ...] = DEFAULT_STRATEGIES,
    seed: int = 42,
) -> dict:
    """Execute a live paired-seed mini-experiment and return grounded summary metrics."""
    root = Path(root)
    config = Config(
        simulation_days=days,
        enable_hub_storms=enable_hub_storms,
        enable_cancellation_recovery=enable_cancellations,
        delay_distribution=delay_distribution,
        random_seed=seed,
    )
    airports = load_airports(str(root / "data" / "airports.json"))
    fleet = load_aircraft(str(root / "data" / "aircraft.json"))
    routes = load_routes(str(root / "data" / "routes.json"))
    generate_schedule(airports, fleet, routes, config)

    rows = []
    for strategy in strategies:
        config.recovery_strategy = strategy
        for idx in range(runs):
            run_fleet = copy.deepcopy(fleet)
            schedule = [f for p in run_fleet.values() for f in p.assigned_flights]
            metrics = run_simulation(schedule, run_fleet, config, seed + idx, airports=airports)
            row = metrics.summary()
            row["simulation_num"] = idx + 1
            row["recovery_strategy"] = strategy
            rows.append(row)

    df = pd.DataFrame(rows)
    stats_table = paired_strategy_comparison(df, metric="total_delay_minutes", baseline="none")
    return {
        "tool": "run_scenario",
        "settings": {
            "days": days,
            "runs": runs,
            "enable_hub_storms": enable_hub_storms,
            "enable_cancellations": enable_cancellations,
            "delay_distribution": delay_distribution,
            "seed": seed,
        },
        "summary_df": df,
        "comparison": stats_table.to_dict(orient="records"),
    }


def explain_ml_model_tool(metrics_path: Path | str = "ml/delay_risk_metrics.json") -> dict:
    """Load saved evaluation metrics for the ML cascade delay risk predictor."""
    p = Path(metrics_path)
    if not p.is_file():
        return {
            "tool": "explain_ml_model",
            "error": "No trained ML model metrics found yet. Train the model first.",
        }
    with open(p) as f:
        data = json.load(f)
    return {"tool": "explain_ml_model", "metrics": data}


def get_storm_impact_tool(results_df: pd.DataFrame) -> dict:
    """Summarize storm-affected flights and delay breakdown from available results."""
    if results_df.empty:
        return {"tool": "get_storm_impact", "error": "No simulation results available."}
    storm_col = results_df["storm_affected_flights"] if "storm_affected_flights" in results_df else None
    total_storms = int(storm_col.sum()) if storm_col is not None else 0
    avg_weather = float(results_df["weather_delay"].mean()) if "weather_delay" in results_df else 0.0
    avg_prop = float(results_df["propagated_delay"].mean()) if "propagated_delay" in results_df else 0.0
    return {
        "tool": "get_storm_impact",
        "total_storm_affected_flights": total_storms,
        "avg_weather_delay_minutes": round(avg_weather, 1),
        "avg_propagated_delay_minutes": round(avg_prop, 1),
    }


def answer_query(query: str, results_df: pd.DataFrame, root: Path | str) -> dict:
    """Deterministic tool-routing dispatcher for natural-language Ops Copilot queries.

    Returns a dict with: `answer` (markdown text), `tool_used`, and `evidence` (structured dict).
    Works fully offline without requiring any API key.
    """
    q = query.strip().lower()

    # 1. Run a fresh what-if storm / cancellation scenario
    if any(kw in q for kw in ("simulate", "what if", "what-if", "run a", "winter storm", "hub storm")):
        storms = any(kw in q for kw in ("storm", "weather", "snow", "winter"))
        cancels = "cancel" in q
        dist = "lognormal" if "lognormal" in q else "uniform"
        days_match = re.search(r"(\d+)\s*[- ]?day", q)
        days = min(7, max(1, int(days_match.group(1)))) if days_match else 3
        ev = run_scenario_tool(
            root=root,
            days=days,
            runs=3,
            enable_hub_storms=storms,
            enable_cancellations=cancels,
            delay_distribution=dist,
        )
        comp = ev["comparison"]
        if not comp:
            return {"answer": "Scenario finished but produced no comparison data.", "tool_used": ev["tool"], "evidence": {}}
        best = comp[0]
        label = "with **hub storms enabled**" if storms else "under **baseline disruptions**"
        cancel_note = " and **strategic cancellations enabled**" if cancels else ""
        answer = (
            f"I ran a live **{days}-day, 3-seed paired scenario** {label}{cancel_note} (`{dist}` delays).\n\n"
            f"- **Best strategy:** `{best['recovery_strategy']}`\n"
            f"- **Mean total delay:** {best['mean']:,.1f} min "
            f"({best['pct_change_vs_baseline']:+.1f}% vs `none`, p={best['paired_t_pvalue']})\n"
            f"- **95% CI:** [{best['ci_95_low']:,.1f}, {best['ci_95_high']:,.1f}] min"
        )
        return {"answer": answer, "tool_used": ev["tool"], "evidence": {"settings": ev["settings"], "comparison": comp}}

    # 2. ML model performance / metrics
    if any(kw in q for kw in ("ml", "model", "auc", "predict", "accuracy", "f1", "classifier")):
        ev = explain_ml_model_tool(Path(root) / "ml" / "delay_risk_metrics.json")
        if "error" in ev:
            return {"answer": ev["error"], "tool_used": ev["tool"], "evidence": ev}
        m = ev["metrics"]
        best = m["best_model"]
        bm = m["models"][best]
        answer = (
            f"The cascade delay risk predictor targets **`propagated_delay >= {m['threshold_minutes']} min`** "
            f"(positive rate: **{m['positive_rate']*100:.1f}%**, {m['n_train']:,} train / {m['n_test']:,} test flights).\n\n"
            f"- **Best model:** `{best}`\n"
            f"- **ROC-AUC:** {bm['roc_auc']:.4f} | **PR-AUC:** {bm['pr_auc']:.4f} | **F1:** {bm['f1']:.4f}"
        )
        return {"answer": answer, "tool_used": ev["tool"], "evidence": ev}

    # 3. Cost comparison
    if any(kw in q for kw in ("cost", "dollar", "expense", "cheapest", "money", "budget")):
        metric = "total_operating_cost" if "total_operating_cost" in results_df.columns else "total_delay_minutes"
        ev = compare_strategies_tool(results_df, metric=metric, baseline="none")
        if "error" in ev:
            return {"answer": ev["error"], "tool_used": ev["tool"], "evidence": ev}
        w = ev["winner"]
        unit = "$" if metric == "total_operating_cost" else " min"
        fmt_mean = f"${w['mean']:,.0f}" if unit == "$" else f"{w['mean']:,.1f} min"
        answer = (
            f"Comparing strategies by **`{metric}`** across paired seeds:\n\n"
            f"- **Lowest cost strategy:** `{w['recovery_strategy']}` (**{fmt_mean}**)\n"
            f"- **Change vs `none`:** {w['pct_change_vs_baseline']:+.1f}% (paired t-test p={w['paired_t_pvalue']})\n"
            f"- **Statistically significant (α=0.05):** `{w['significant_0_05']}`"
        )
        return {"answer": answer, "tool_used": ev["tool"], "evidence": ev}

    # 4. Storm / weather impact
    if any(kw in q for kw in ("storm", "weather")):
        ev = get_storm_impact_tool(results_df)
        if "error" in ev:
            return {"answer": ev["error"], "tool_used": ev["tool"], "evidence": ev}
        answer = (
            f"Across the loaded dataset:\n\n"
            f"- **Storm-affected flight legs:** {ev['total_storm_affected_flights']:,}\n"
            f"- **Average weather delay per run:** {ev['avg_weather_delay_minutes']:,.1f} min\n"
            f"- **Average propagated delay per run:** {ev['avg_propagated_delay_minutes']:,.1f} min"
        )
        return {"answer": answer, "tool_used": ev["tool"], "evidence": ev}

    # 5. Default: paired strategy comparison on total delay
    ev = compare_strategies_tool(results_df, metric="total_delay_minutes", baseline="none")
    if "error" in ev:
        return {"answer": ev["error"], "tool_used": ev["tool"], "evidence": ev}
    w = ev["winner"]
    answer = (
        f"Across the loaded simulation results (**{w['n_runs']} paired runs**):\n\n"
        f"- **Best strategy by total delay:** `{w['recovery_strategy']}`\n"
        f"- **Mean total delay:** {w['mean']:,.1f} min (95% CI: [{w['ci_95_low']:,.1f}, {w['ci_95_high']:,.1f}])\n"
        f"- **Reduction vs `none`:** {w['pct_change_vs_baseline']:+.1f}% "
        f"(paired t-test p={w['paired_t_pvalue']}, significant={w['significant_0_05']})"
    )
    return {"answer": answer, "tool_used": ev["tool"], "evidence": ev}
