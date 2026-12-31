"""Calibrate Airline-Recovery-Simulator from BTS On-Time Performance CSV/TSV files.

Designed for large carrier extracts (e.g., ~1.2M Southwest WN flights per year)
without committing raw CSVs to git. Exports a compact JSON calibration summary.

Usage:
    python -m bts.calibrate --input path/to/wn_2024.csv --output data/bts_calibration_2024.json --top-airports 20
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

USEFUL_COLUMNS = [
    "Year",
    "Month",
    "DayOfWeek",
    "FlightDate",
    "Reporting_Airline",
    "Tail_Number",
    "Origin",
    "Dest",
    "RouteKey",
    "CRSDepTime",
    "CRSArrTime",
    "DepDelayMinutes",
    "ArrDelayMinutes",
    "Cancelled",
    "CancellationCode",
    "Diverted",
    "CRSElapsedTime",
    "ActualElapsedTime",
    "AirTime",
    "TaxiOut",
    "TaxiIn",
    "Distance",
    "CarrierDelay",
    "WeatherDelay",
    "NASDelay",
    "SecurityDelay",
    "LateAircraftDelay",
]

DELAY_COLUMNS = {
    "weather": "WeatherDelay",
    "nas": "NASDelay",
    "carrier": "CarrierDelay",
    "security": "SecurityDelay",
    "late_aircraft": "LateAircraftDelay",
}


def read_bts_file(path: Path | str, usecols: list[str] | None = None) -> pd.DataFrame:
    """Load a BTS CSV or TSV file, auto-detecting delimiter and keeping only available columns."""
    p = Path(path)
    # Detect delimiter from the header line (tab vs comma)
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        header = f.readline()
    sep = "\t" if header.count("\t") > header.count(",") else ","

    if usecols is not None:
        header_cols = [c.strip() for c in header.strip().split(sep)]
        keep = [c for c in usecols if c in header_cols]
    else:
        keep = None

    return pd.read_csv(p, sep=sep, usecols=keep, low_memory=False)


def _delay_distribution_summary(series: pd.Series) -> dict:
    """Summarize positive delay frequency and distribution quantiles."""
    vals = pd.to_numeric(series, errors="coerce").fillna(0.0)
    total = int(len(vals))
    pos = vals[vals > 0]
    if total == 0:
        return {
            "probability": 0.0,
            "mean_when_delayed": 0.0,
            "std_when_delayed": 0.0,
            "median_when_delayed": 0.0,
            "p90_when_delayed": 0.0,
            "max_delay": 0.0,
            "mean_overall": 0.0,
        }
    if len(pos) == 0:
        return {
            "probability": 0.0,
            "mean_when_delayed": 0.0,
            "std_when_delayed": 0.0,
            "median_when_delayed": 0.0,
            "p90_when_delayed": 0.0,
            "max_delay": 0.0,
            "mean_overall": 0.0,
        }
    return {
        "probability": round(float(len(pos) / total), 5),
        "mean_when_delayed": round(float(pos.mean()), 2),
        "std_when_delayed": round(float(pos.std(ddof=0)), 2),
        "median_when_delayed": round(float(pos.median()), 2),
        "p90_when_delayed": round(float(np.percentile(pos, 90)), 2),
        "max_delay": round(float(pos.max()), 2),
        "mean_overall": round(float(vals.mean()), 2),
    }


def _select_airports(
    df: pd.DataFrame,
    airports: list[str] | None = None,
    top_airports: int | None = 20,
) -> list[str]:
    if airports:
        return sorted({a.strip().upper() for a in airports if a.strip()})
    if top_airports is None or top_airports <= 0:
        return sorted(set(df["Origin"].dropna().astype(str)) | set(df["Dest"].dropna().astype(str)))
    counts = pd.concat([df["Origin"], df["Dest"]]).dropna().astype(str).value_counts()
    return sorted(counts.head(top_airports).index.tolist())


def calibrate_dataframe(
    df: pd.DataFrame,
    airports: list[str] | None = None,
    top_airports: int | None = 20,
    min_route_flights: int = 1,
) -> dict:
    """Compute directional route stats, delay models, and validation targets from a BTS DataFrame."""
    total_rows = int(len(df))
    if total_rows == 0:
        raise ValueError("Input BTS DataFrame is empty.")

    work = df.copy()
    work["Origin"] = work["Origin"].astype(str).str.strip().str.upper()
    work["Dest"] = work["Dest"].astype(str).str.strip().str.upper()
    if "RouteKey" not in work.columns or work["RouteKey"].isna().all():
        work["RouteKey"] = work["Origin"] + "-" + work["Dest"]
    else:
        work["RouteKey"] = work["RouteKey"].astype(str).str.strip()

    # Keep only flights inside the selected sub-network (keeps graph dense & sim fast)
    selected = _select_airports(work, airports=airports, top_airports=top_airports)
    selected_set = set(selected)
    filtered = work[work["Origin"].isin(selected_set) & work["Dest"].isin(selected_set)].copy()

    # Ensure numeric columns exist
    for col in [
        "Cancelled",
        "Diverted",
        "AirTime",
        "TaxiOut",
        "TaxiIn",
        "CRSElapsedTime",
        "Distance",
        *DELAY_COLUMNS.values(),
    ]:
        if col in filtered.columns:
            filtered[col] = pd.to_numeric(filtered[col], errors="coerce").fillna(0.0)
        else:
            filtered[col] = 0.0

    operating = filtered[(filtered["Cancelled"] == 0) & (filtered["Diverted"] == 0)].copy()

    years = sorted(
        int(y) for y in pd.to_numeric(filtered["Year"], errors="coerce").dropna().unique()
    ) if "Year" in filtered.columns else []
    carriers = sorted(
        str(c) for c in filtered["Reporting_Airline"].dropna().unique()
    ) if "Reporting_Airline" in filtered.columns else []

    cancel_rate = float(filtered["Cancelled"].mean()) if len(filtered) else 0.0
    cancel_codes = {}
    if "CancellationCode" in filtered.columns:
        code_counts = (
            filtered.loc[filtered["Cancelled"] == 1, "CancellationCode"]
            .dropna()
            .astype(str)
            .str.strip()
        )
        code_counts = code_counts[code_counts != ""]
        cancel_codes = {str(k): int(v) for k, v in code_counts.value_counts().items()}

    # Delay cause models (network-wide over completed flights)
    delay_models = {
        key: _delay_distribution_summary(operating[col])
        for key, col in DELAY_COLUMNS.items()
    }

    # Airport-level delay probabilities for origin hubs (weather, NAS, carrier)
    airport_delays = {}
    for code, grp in operating.groupby("Origin"):
        airport_delays[str(code)] = {
            "flights": int(len(grp)),
            "avg_taxi_out": round(float(grp["TaxiOut"].mean()), 2),
            "weather": _delay_distribution_summary(grp["WeatherDelay"]),
            "nas": _delay_distribution_summary(grp["NASDelay"]),
            "carrier": _delay_distribution_summary(grp["CarrierDelay"]),
        }

    # Directional RouteKey stats (preserves eastbound/westbound asymmetry!)
    routes = {}
    for route_key, grp in operating.groupby("RouteKey"):
        if len(grp) < min_route_flights:
            continue
        origin, dest = str(grp["Origin"].iloc[0]), str(grp["Dest"].iloc[0])
        routes[str(route_key)] = {
            "origin": origin,
            "destination": dest,
            "bidirectional": False,
            "flights": int(len(grp)),
            "avg_distance": round(float(grp["Distance"].mean()), 1),
            "avg_crs_elapsed_time": round(float(grp["CRSElapsedTime"].mean()), 1),
            "avg_air_time": round(float(grp["AirTime"].mean()), 1),
            "std_air_time": round(float(grp["AirTime"].std(ddof=0)), 1),
            "avg_taxi_out": round(float(grp["TaxiOut"].mean()), 1),
            "avg_taxi_in": round(float(grp["TaxiIn"].mean()), 1),
            "weather_prob": round(float((grp["WeatherDelay"] > 0).mean()), 5),
            "nas_prob": round(float((grp["NASDelay"] > 0).mean()), 5),
            "carrier_prob": round(float((grp["CarrierDelay"] > 0).mean()), 5),
            "late_aircraft_prob": round(float((grp["LateAircraftDelay"] > 0).mean()), 5),
        }

    # Ground-truth validation benchmark for LateAircraftDelay (propagated delay)
    late_vals = operating["LateAircraftDelay"]
    validation_targets = {
        "late_aircraft_mean_minutes": round(float(late_vals.mean()), 2) if len(late_vals) else 0.0,
        "late_aircraft_p90_minutes": round(float(np.percentile(late_vals, 90)), 2) if len(late_vals) else 0.0,
        "late_aircraft_p95_minutes": round(float(np.percentile(late_vals, 95)), 2) if len(late_vals) else 0.0,
        "late_aircraft_pct_ge_15": round(float((late_vals >= 15).mean() * 100.0), 2) if len(late_vals) else 0.0,
        "late_aircraft_pct_ge_30": round(float((late_vals >= 30).mean() * 100.0), 2) if len(late_vals) else 0.0,
    }

    # Directly usable defaults for config.Config(...)
    w_mod = delay_models["weather"]
    n_mod = delay_models["nas"]
    c_mod = delay_models["carrier"]
    avg_taxi = float(operating["TaxiOut"].mean() + operating["TaxiIn"].mean()) if len(operating) else 15.0
    recommended_config = {
        "delay_distribution": "lognormal",
        "weather_delay_probability": w_mod["probability"],
        "weather_delay_min": 5 if w_mod["probability"] > 0 else 0,
        "weather_delay_max": max(60, int(round(w_mod["p90_when_delayed"]))),
        "gate_delay_probability": n_mod["probability"],
        "gate_delay_min": 5 if n_mod["probability"] > 0 else 0,
        "gate_delay_max": max(30, int(round(n_mod["p90_when_delayed"]))),
        "maintenance_probability": c_mod["probability"],
        "maintenance_delay_min": 10 if c_mod["probability"] > 0 else 0,
        "maintenance_delay_max": max(60, int(round(c_mod["p90_when_delayed"]))),
        "taxi_buffer": round(avg_taxi),
    }

    return {
        "years": years,
        "carriers": carriers,
        "total_rows_scanned": total_rows,
        "filtered_rows": int(len(filtered)),
        "completed_rows": int(len(operating)),
        "selected_airports": selected,
        "cancellation_rate": round(cancel_rate, 5),
        "cancellation_codes": cancel_codes,
        "delay_models": delay_models,
        "validation_targets": validation_targets,
        "recommended_config": recommended_config,
        "airport_delays": airport_delays,
        "routes": routes,
    }


def main():
    parser = argparse.ArgumentParser(description="Calibrate simulator parameters from a BTS CSV/TSV file.")
    parser.add_argument("--input", required=True, help="Path to raw BTS CSV or TSV file")
    parser.add_argument("--output", required=True, help="Path to output JSON calibration file")
    parser.add_argument("--top-airports", type=int, default=20, help="Keep top N airports by flight volume (0 = all)")
    parser.add_argument("--airports", nargs="*", help="Explicit list of IATA airport codes to keep")
    parser.add_argument("--min-route-flights", type=int, default=10, help="Minimum flights per directional RouteKey")
    args = parser.parse_args()

    df = read_bts_file(args.input, usecols=USEFUL_COLUMNS)
    summary = calibrate_dataframe(
        df,
        airports=args.airports,
        top_airports=args.top_airports if not args.airports else None,
        min_route_flights=args.min_route_flights,
    )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print(
        f"Calibrated {summary['completed_rows']:,} operating flights across "
        f"{len(summary['selected_airports'])} airports and {len(summary['routes'])} "
        f"directional routes -> {out_path}"
    )


if __name__ == "__main__":
    main()
