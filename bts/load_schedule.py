"""Load real aircraft rotations from a BTS On-Time Performance CSV/TSV extract.

Reconstructs Aircraft and Flight objects grouped by Tail_Number so the simulator
can replay real airline schedules (e.g., Southwest WN) instead of synthetic rotations.
"""

from __future__ import annotations

import pandas as pd

from bts.calibrate import read_bts_file
from classes import Aircraft, Flight


SCHEDULE_COLUMNS = [
    "FlightDate",
    "Reporting_Airline",
    "Tail_Number",
    "Flight_Number_Reporting_Airline",
    "Origin",
    "Dest",
    "CRSDepTime",
    "CRSArrTime",
    "CRSElapsedTime",
    "Cancelled",
    "Diverted",
]


def parse_hhmm_to_minutes(value) -> int:
    """Convert BTS HHMM scheduled time (e.g. 930, '0930', 2400) to minutes since midnight."""
    if pd.isna(value):
        return 0
    s = str(value).strip().split(".")[0].zfill(4)
    hh = int(s[:-2])
    mm = int(s[-2:])
    return hh * 60 + mm


def build_fleet_from_bts(
    df: pd.DataFrame,
    start_date: str | None = None,
    end_date: str | None = None,
    airports: list[str] | None = None,
    max_aircraft: int | None = None,
    num_reserve_aircraft: int = 0,
) -> tuple[dict[str, Aircraft], list[Flight]]:
    """Build simulator `(fleet, schedule)` directly from a BTS DataFrame."""
    work = df.copy()
    work["Origin"] = work["Origin"].astype(str).str.strip().str.upper()
    work["Dest"] = work["Dest"].astype(str).str.strip().str.upper()
    work["Tail_Number"] = work["Tail_Number"].fillna("").astype(str).str.strip()
    work = work[work["Tail_Number"] != ""].copy()

    # Date filtering
    work["_date"] = pd.to_datetime(work["FlightDate"], errors="coerce")
    work = work.dropna(subset=["_date"]).copy()
    if start_date:
        work = work[work["_date"] >= pd.to_datetime(start_date)]
    if end_date:
        work = work[work["_date"] <= pd.to_datetime(end_date)]

    if airports:
        allowed = {a.strip().upper() for a in airports}
        work = work[work["Origin"].isin(allowed) & work["Dest"].isin(allowed)]

    if work.empty:
        return {}, []

    # Exclude cancelled/diverted rows only if you want planned-vs-completed; keep planned schedule
    min_date = work["_date"].min()
    work["_day_idx"] = (work["_date"] - min_date).dt.days
    work["_dep_min"] = work["CRSDepTime"].apply(parse_hhmm_to_minutes) + work["_day_idx"] * 1440
    work["_elapsed"] = pd.to_numeric(work["CRSElapsedTime"], errors="coerce").fillna(90.0).clip(lower=15.0)
    work["_arr_min"] = work["_dep_min"] + work["_elapsed"].round().astype(int)

    # Optionally cap fleet size to the busiest tails for fast interactive simulation
    tail_order = work["Tail_Number"].value_counts().index.tolist()
    if max_aircraft is not None and max_aircraft > 0:
        tail_order = tail_order[:max_aircraft]
        work = work[work["Tail_Number"].isin(set(tail_order))]

    fleet: dict[str, Aircraft] = {}
    schedule: list[Flight] = []

    for tail in tail_order:
        tail_rows = work[work["Tail_Number"] == tail].sort_values("_dep_min")
        first_origin = str(tail_rows["Origin"].iloc[0])
        plane = Aircraft(tail_number=tail, base=first_origin, reserve=False)

        for row_idx, row in enumerate(tail_rows.to_dict("records"), start=1):
            flt_num = row.get("Flight_Number_Reporting_Airline", row_idx)
            carrier = row.get("Reporting_Airline", "WN")
            day_idx = int(row["_day_idx"])
            flight_id = f"{carrier}{flt_num}_{day_idx + 1}_{row_idx}"
            dep_min = int(row["_dep_min"])
            arr_min = int(row["_arr_min"])
            flight = Flight(
                flight_id=flight_id,
                aircraft_id=tail,
                origin=str(row["Origin"]),
                destination=str(row["Dest"]),
                scheduled_departure=dep_min,
                scheduled_arrival=arr_min,
                simulation_day=day_idx + 1,
            )
            plane.assigned_flights.append(flight)
            schedule.append(flight)

        fleet[tail] = plane

    # Optional idle reserve aircraft parked at the busiest origin hubs
    if num_reserve_aircraft > 0:
        top_hubs = work["Origin"].value_counts().index.tolist()
        for r_idx in range(num_reserve_aircraft):
            hub = top_hubs[r_idx % len(top_hubs)]
            tail = f"RES-{r_idx + 1:02d}"
            fleet[tail] = Aircraft(tail_number=tail, base=hub, reserve=True)

    return fleet, schedule


def load_schedule_from_bts_file(
    path: str,
    start_date: str | None = None,
    end_date: str | None = None,
    airports: list[str] | None = None,
    max_aircraft: int | None = 40,
    num_reserve_aircraft: int = 4,
) -> tuple[dict[str, Aircraft], list[Flight]]:
    """Read a BTS CSV/TSV file and return `(fleet, schedule)` ready for `run_simulation`."""
    df = read_bts_file(path, usecols=SCHEDULE_COLUMNS)
    return build_fleet_from_bts(
        df,
        start_date=start_date,
        end_date=end_date,
        airports=airports,
        max_aircraft=max_aircraft,
        num_reserve_aircraft=num_reserve_aircraft,
    )
