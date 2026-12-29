import copy

import pandas as pd
import streamlit as st

from config import Config
from helper import collect_flight_results
from loaders import load_aircraft, load_airports, load_routes
from scheduler import generate_schedule
from simulation import run_simulation


STRATEGIES = {
    "No recovery": "none",
    "Activate reserve": "activateReserve",
    "Activate and reposition reserve": "activateReserveReposition",
    "Swap aircraft": "aircraftSwap",
    "Cyclical aircraft swap": "cyclicalAircraftSwap",
    "Quick-turn ground handling": "quickTurn",
    "Airborne speed-up (Cost Index)": "speedUpRecovery",
    "OR-Tools optimized recovery": "optimizedRecovery",
    "ML proactive recovery": "proactiveML",
    "Hybrid (OR-Tools + Quick-Turn + Speed-Up)": "hybridRecovery",
}
ALL_STRATEGIES_LABEL = "All strategies"


def _run_simulations(root, settings, progress):
    config = Config(
        simulation_days=settings["simulation_days"],
        recovery_strategy=settings["recovery_strategies"][0],
        recovery_threshold_minutes=settings["recovery_threshold_minutes"],
        delay_distribution=settings["delay_distribution"],
        enable_hub_storms=settings["enable_hub_storms"],
        enable_cancellation_recovery=settings["enable_cancellations"],
        enable_passenger_impact=settings["enable_passenger_impact"],
        enable_crew_constraints=settings["enable_crew_constraints"],
        weather_delay_probability=settings["weather_probability"],
        weather_delay_min=settings["weather_min"],
        weather_delay_max=settings["weather_max"],
        gate_delay_probability=settings["gate_probability"],
        gate_delay_min=settings["gate_min"],
        gate_delay_max=settings["gate_max"],
        maintenance_probability=settings["maintenance_probability"],
        maintenance_delay_min=settings["maintenance_min"],
        maintenance_delay_max=settings["maintenance_max"],
        random_seed=settings["seed"],
    )
    airports = load_airports(str(root / "data" / "airports.json"))
    fleet = load_aircraft(str(root / "data" / "aircraft.json"))
    routes = load_routes(str(root / "data" / "routes.json"))
    generate_schedule(airports, fleet, routes, config)

    summary_rows = []
    flight_rows = []
    total_runs = settings["runs"] * len(settings["recovery_strategies"])
    completed_runs = 0
    for strategy in settings["recovery_strategies"]:
        config.recovery_strategy = strategy
        for index in range(settings["runs"]):
            run_fleet = copy.deepcopy(fleet)
            schedule = [
                flight
                for aircraft in run_fleet.values()
                for flight in aircraft.assigned_flights
            ]
            seed = settings["seed"] + index
            metrics = run_simulation(
                schedule,
                run_fleet,
                config,
                seed,
                airports=airports,
            )
            summary = metrics.summary()
            summary["simulation_num"] = index + 1
            summary["recovery_strategy"] = strategy
            summary_rows.append(summary)
            flight_rows.extend(
                collect_flight_results(schedule, index + 1, strategy)
            )
            completed_runs += 1
            progress.progress(completed_runs / total_runs)

    return pd.DataFrame(summary_rows), pd.DataFrame(flight_rows)


def render(root):
    st.title("Create a simulation")
    st.caption(
        "Set the operating horizon, hub storm disruptions, delay distribution, and recovery policy. "
        "Your scenario runs in this dashboard session."
    )

    with st.form("create_simulation_form"):
        st.subheader("Scenario")
        scenario_columns = st.columns(3)
        runs = scenario_columns[0].number_input(
            "Simulation runs",
            min_value=1,
            max_value=100,
            value=5,
            help="More runs give a steadier comparison but take longer.",
        )
        days = scenario_columns[1].number_input(
            "Operating days",
            min_value=1,
            max_value=30,
            value=5,
        )
        strategy_label = scenario_columns[2].selectbox(
            "Recovery strategy",
            [ALL_STRATEGIES_LABEL, *STRATEGIES],
        )

        threshold_column, seed_column, dist_column = st.columns(3)
        recovery_threshold = threshold_column.number_input(
            "Recovery trigger (minutes)",
            min_value=0,
            max_value=360,
            value=30,
            help="Recovery is attempted when a connection delay reaches this threshold.",
        )
        seed = seed_column.number_input(
            "Random seed",
            min_value=0,
            max_value=2**31 - 1,
            value=42,
            help="Use the same seed and settings to reproduce a scenario.",
        )
        delay_distribution = dist_column.selectbox(
            "Delay distribution",
            ["uniform", "lognormal"],
            help="Lognormal adds a realistic right tail of severe delays.",
        )

        opt_col1, opt_col2, opt_col3, opt_col4 = st.columns(4)
        enable_hub_storms = opt_col1.checkbox(
            "Hub weather storms",
            value=True,
            help="Random multi-hour storms delay all departures from affected hub airports.",
        )
        enable_cancellations = opt_col2.checkbox(
            "Strategic cancellations",
            value=False,
            help="Cancel flights whose unrecovered delay exceeds 4 hours.",
        )
        enable_passenger_impact = opt_col3.checkbox(
            "Passenger misconnections",
            value=True,
            help="Track booked passengers, delay minutes, and missed hub connections.",
        )
        enable_crew_constraints = opt_col4.checkbox(
            "Crew duty limits (FAR 117)",
            value=True,
            help="Enforce simplified 11-hour daily Flight Duty Period with reserve crew call-ins.",
        )

        st.subheader("Disruption probabilities")
        probability_columns = st.columns(3)
        weather_probability = probability_columns[0].number_input(
            "Weather (%)",
            min_value=0,
            max_value=80,
            value=8,
            step=1,
        ) / 100

        gate_probability = probability_columns[1].number_input(
            "Gate (%)",
            min_value=0,
            max_value=80,
            value=8,
            step=1,
        ) / 100

        maintenance_probability = probability_columns[2].number_input(
            "Maintenance (%)",
            min_value=0,
            max_value=50,
            value=2,
            step=1,
        ) / 100

        with st.expander("Customize delay ranges"):
            range_columns = st.columns(3)
            weather_min = range_columns[0].number_input(
                "Weather minimum (minutes)", 0, 360, 15
            )
            weather_max = range_columns[0].number_input(
                "Weather maximum (minutes)", 0, 360, 60
            )
            gate_min = range_columns[1].number_input(
                "Gate minimum (minutes)", 0, 360, 5
            )
            gate_max = range_columns[1].number_input(
                "Gate maximum (minutes)", 0, 360, 25
            )
            maintenance_min = range_columns[2].number_input(
                "Maintenance minimum (minutes)", 0, 720, 30
            )
            maintenance_max = range_columns[2].number_input(
                "Maintenance maximum (minutes)", 0, 720, 120
            )

        submitted = st.form_submit_button(
            "Run simulation",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        ranges = (
            ("Weather", weather_min, weather_max),
            ("Gate", gate_min, gate_max),
            ("Maintenance", maintenance_min, maintenance_max),
        )
        invalid_ranges = [
            name for name, minimum, maximum in ranges if maximum < minimum
        ]
        if invalid_ranges:
            st.error(
                "Each maximum delay must be at least its minimum: "
                + ", ".join(invalid_ranges)
                + "."
            )
        else:
            recovery_strategies = (
                list(STRATEGIES.values())
                if strategy_label == ALL_STRATEGIES_LABEL
                else [STRATEGIES[strategy_label]]
            )
            settings = {
                "runs": int(runs),
                "simulation_days": int(days),
                "recovery_strategies": recovery_strategies,
                "recovery_threshold_minutes": int(recovery_threshold),
                "delay_distribution": delay_distribution,
                "enable_hub_storms": bool(enable_hub_storms),
                "enable_cancellations": bool(enable_cancellations),
                "enable_passenger_impact": bool(enable_passenger_impact),
                "enable_crew_constraints": bool(enable_crew_constraints),
                "seed": int(seed),
                "weather_probability": weather_probability,
                "weather_min": int(weather_min),
                "weather_max": int(weather_max),
                "gate_probability": gate_probability,
                "gate_min": int(gate_min),
                "gate_max": int(gate_max),
                "maintenance_probability": maintenance_probability,
                "maintenance_min": int(maintenance_min),
                "maintenance_max": int(maintenance_max),
            }
            progress = st.progress(
                0,
                text=(
                    "Building schedule and running scenario..."
                    if len(recovery_strategies) == 1
                    else "Building schedule and comparing all recovery strategies..."
                ),
            )
            summary, flights = _run_simulations(root, settings, progress)
            st.session_state["simulation_results"] = summary
            st.session_state["flight_results"] = flights
            st.session_state["simulation_settings"] = settings
            progress.empty()
            st.success(
                f"Completed {len(summary)} simulation run(s) across "
                f"{len(recovery_strategies)} strateg"
                f"{'y' if len(recovery_strategies) == 1 else 'ies'} and generated "
                f"{len(flights):,} flight records."
            )

    if "simulation_results" in st.session_state:
        results = st.session_state["simulation_results"]
        st.subheader("Latest run")
        first, second, third = st.columns(3)
        first.metric("Runs", f"{len(results):,}")
        second.metric(
            "Average total delay",
            f"{results['total_delay_minutes'].mean():,.0f} min",
        )
        third.metric(
            "Average operating cost",
            f"${results['total_operating_cost'].mean():,.0f}"
            if "total_operating_cost" in results
            else "N/A",
        )
        st.dataframe(results, hide_index=True, use_container_width=True)
        st.caption("Open Overview for paired significance tests or Ops Copilot to ask what-if questions.")
