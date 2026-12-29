"""Leakage-free ML cascade delay risk predictor and proactive recovery policy.

Predicts whether a flight leg will experience a propagated delay exceeding the
recovery threshold (>= 30 min by default) using only features known prior to
departure (route geography, hub sizes, schedule timing, active storm flag, etc.).
"""

from __future__ import annotations

import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, f1_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

HUB_SIZE_MAP = {"small": 0, "medium": 1, "major": 2}

MODEL_PATH = Path("ml/delay_risk_model.pkl")
METRICS_PATH = Path("ml/delay_risk_metrics.json")

NUMERIC_FEATURES = [
    "scheduled_flight_minutes",
    "distance_miles",
    "departure_hour",
    "simulation_day",
    "origin_hub_rank",
    "dest_hub_rank",
    "storm_affected",
    "incoming_delay_minutes",
]

CATEGORICAL_FEATURES = ["origin", "destination"]


def build_feature_frame(flights_df: pd.DataFrame, airports: dict | None = None) -> pd.DataFrame:
    """Build a leakage-free feature DataFrame from flight-level simulation CSV records."""
    df = flights_df.copy()

    df["scheduled_flight_minutes"] = (
        df["scheduled_arrival"] - df["scheduled_departure"]
    ).clip(lower=1)
    df["departure_hour"] = (df["scheduled_departure"] % 1440) / 60.0
    if "simulation_day" not in df.columns:
        df["simulation_day"] = (df["scheduled_departure"] // 1440) + 1
    if "storm_affected" not in df.columns:
        df["storm_affected"] = 0
    df["storm_affected"] = df["storm_affected"].astype(int)

    # Distance & hub rank lookup
    if airports:
        def _dist(row):
            o = airports.get(row["origin"])
            d = airports.get(row["destination"])
            return o.distance_to(d) if o and d else 0.0

        df["distance_miles"] = df.apply(_dist, axis=1)
        df["origin_hub_rank"] = df["origin"].map(
            lambda code: HUB_SIZE_MAP.get(airports[code].hub_size, 0) if code in airports else 0
        )
        df["dest_hub_rank"] = df["destination"].map(
            lambda code: HUB_SIZE_MAP.get(airports[code].hub_size, 0) if code in airports else 0
        )
    else:
        df["distance_miles"] = df["scheduled_flight_minutes"] * (400.0 / 60.0)
        df["origin_hub_rank"] = 1
        df["dest_hub_rank"] = 1

    # Incoming delay approximation (only prior-leg delay known before departure of current leg)
    # Sort within simulation/aircraft to prevent leakage from future flights
    sort_cols = [c for c in ["simulation_num", "recovery_strategy", "aircraft", "scheduled_departure"] if c in df.columns]
    if sort_cols:
        df = df.sort_values(sort_cols)
        group_cols = [c for c in ["simulation_num", "recovery_strategy", "aircraft"] if c in df.columns]
        if group_cols:
            df["incoming_delay_minutes"] = df.groupby(group_cols)["delay_minutes"].shift(1).fillna(0.0)
        else:
            df["incoming_delay_minutes"] = 0.0
    else:
        df["incoming_delay_minutes"] = 0.0

    return df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]


def _make_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            ("num", StandardScaler(), NUMERIC_FEATURES),
            (
                "cat",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                CATEGORICAL_FEATURES,
            ),
        ]
    )


def train_delay_risk_model(
    flights_df: pd.DataFrame,
    airports: dict | None = None,
    threshold_minutes: int = 30,
    save_dir: Path | str = "ml",
    test_size: float = 0.2,
    random_state: int = 42,
) -> dict:
    """Train Logistic Regression baseline and HistGradientBoosting model; save the winner."""
    if flights_df.empty or "propagated_delay" not in flights_df.columns:
        raise ValueError("flights_df must be non-empty and contain propagated_delay")

    # Use no-recovery rows when available so labels reflect true unmitigated cascade risk
    if "recovery_strategy" in flights_df.columns and (flights_df["recovery_strategy"] == "none").any():
        train_df = flights_df[flights_df["recovery_strategy"] == "none"].copy()
    else:
        train_df = flights_df.copy()

    X = build_feature_frame(train_df, airports=airports)
    # Re-align target y with the sorted index produced by build_feature_frame
    y_series = (train_df.loc[X.index, "propagated_delay"] >= threshold_minutes).astype(int)

    # Cap training rows AFTER feature engineering so groupby().shift(1) stays exact
    if len(X) > 40000:
        sample_idx = X.sample(n=40000, random_state=random_state).index
        X = X.loc[sample_idx]
        y_series = y_series.loc[sample_idx]

    y = y_series.to_numpy()

    if len(np.unique(y)) < 2:
        raise ValueError("Target has only one class; run a scenario with more disruptions.")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=random_state, stratify=y
    )

    models = {
        "logistic_regression": Pipeline(
            [
                ("prep", _make_preprocessor()),
                ("clf", LogisticRegression(max_iter=500, class_weight="balanced")),
            ]
        ),
        "hist_gradient_boosting": Pipeline(
            [
                ("prep", _make_preprocessor()),
                (
                    "clf",
                    HistGradientBoostingClassifier(
                        max_depth=6,
                        learning_rate=0.08,
                        max_iter=150,
                        random_state=random_state,
                    ),
                ),
            ]
        ),
    }

    report = {
        "threshold_minutes": int(threshold_minutes),
        "n_train": int(len(X_train)),
        "n_test": int(len(X_test)),
        "positive_rate": round(float(y.mean()), 4),
        "models": {},
    }

    best_name = None
    best_auc = -1.0
    best_pipeline = None

    for name, pipe in models.items():
        pipe.fit(X_train, y_train)
        probs = pipe.predict_proba(X_test)[:, 1]
        preds = (probs >= 0.5).astype(int)
        auc = float(roc_auc_score(y_test, probs))
        ap = float(average_precision_score(y_test, probs))
        f1 = float(f1_score(y_test, preds, zero_division=0))
        report["models"][name] = {
            "roc_auc": round(auc, 4),
            "pr_auc": round(ap, 4),
            "f1": round(f1, 4),
        }
        if auc > best_auc:
            best_auc = auc
            best_name = name
            best_pipeline = pipe

    report["best_model"] = best_name

    save_path = Path(save_dir)
    save_path.mkdir(parents=True, exist_ok=True)
    with open(save_path / "delay_risk_model.pkl", "wb") as f:
        pickle.dump(best_pipeline, f)
    with open(save_path / "delay_risk_metrics.json", "w") as f:
        json.dump(report, f, indent=2)

    return report


def load_delay_risk_model(path: Path | str = MODEL_PATH):
    p = Path(path)
    if not p.is_file():
        return None
    with open(p, "rb") as f:
        return pickle.load(f)


def predict_cascade_risk(model, flight, incoming_delay: int, state) -> float:
    """Predict probability that `flight` will trigger a cascade delay >= threshold."""
    if model is None:
        return 0.0
    origin_obj = state.airports.get(flight.origin) if state.airports else None
    dest_obj = state.airports.get(flight.destination) if state.airports else None
    distance = origin_obj.distance_to(dest_obj) if origin_obj and dest_obj else flight.flight_time * (400.0 / 60.0)
    origin_rank = HUB_SIZE_MAP.get(origin_obj.hub_size, 0) if origin_obj else 1
    dest_rank = HUB_SIZE_MAP.get(dest_obj.hub_size, 0) if dest_obj else 1

    # Check if flight's origin currently has a storm window
    storm_flag = 0
    for start, end, _ in state.storm_windows.get(flight.origin, []):
        if start <= flight.actual_departure <= end:
            storm_flag = 1
            break

    row = pd.DataFrame(
        [
            {
                "scheduled_flight_minutes": max(1, flight.flight_time),
                "distance_miles": distance,
                "departure_hour": (flight.scheduled_departure % 1440) / 60.0,
                "simulation_day": flight.simulation_day or ((flight.scheduled_departure // 1440) + 1),
                "origin_hub_rank": origin_rank,
                "dest_hub_rank": dest_rank,
                "storm_affected": storm_flag,
                "incoming_delay_minutes": float(incoming_delay),
                "origin": flight.origin,
                "destination": flight.destination,
            }
        ]
    )
    return float(model.predict_proba(row)[0, 1])


class ProactiveMLRecovery:
    """ML-guided proactive recovery policy.

    Uses the trained cascade-risk classifier to trigger recovery *before* delay
    crosses the static 30-minute threshold, then delegates execution to the
    OR-Tools OptimizedRecovery solver (falling back to reserve reposition).
    """

    is_proactive = True

    def __init__(self, model_path: Path | str = MODEL_PATH):
        self.model = load_delay_risk_model(model_path)
        from recovery.optimizer import OptimizedRecovery

        self.solver = OptimizedRecovery()

    def should_trigger_proactively(self, event, delay, state) -> bool:
        if self.model is None or delay <= 0:
            return False
        source_plane = state.fleet.get(event.flight.aircraft_id)
        if not source_plane or source_plane.next_flight_index >= len(source_plane.assigned_flights):
            return False
        next_flight = source_plane.assigned_flights[source_plane.next_flight_index]
        risk = predict_cascade_risk(self.model, next_flight, delay, state)
        return risk >= state.config.ml_risk_threshold

    def recover(self, event, delay, state):
        return self.solver.recover(event, delay, state)
