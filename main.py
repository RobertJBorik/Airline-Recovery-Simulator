import argparse
import copy
import random
import pandas as pd

from analysis import paired_strategy_comparison
from config import Config
from loaders import load_airports, load_aircraft, load_routes
from scheduler import generate_schedule
from simulation import run_simulation
from helper import collect_flight_results


DEFAULT_STRATEGIES = (
    "none",
    "activateReserve",
    "activateReserveReposition",
    "aircraftSwap",
    "cyclicalAircraftSwap",
    "quickTurn",
    "speedUpRecovery",
    "optimizedRecovery",
    "proactiveML",
    "hybridRecovery",
)


def run_experiment(
    num_simulations=50,
    strategies=DEFAULT_STRATEGIES,
    config=None,
):
    if config is None:
        config = Config()

    airports = load_airports("data/airports.json")
    aircraft = load_aircraft("data/aircraft.json")
    routes = load_routes("data/routes.json")

    master_rng = random.Random(config.random_seed)
    simulation_seeds = [master_rng.randint(0, 2**32 - 1) for _ in range(num_simulations)]

    # Generate base schedule
    generate_schedule(airports, aircraft, routes, config)

    sim_results = []
    flight_results = []

    for strategy in strategies:
        config.recovery_strategy = strategy

        for i, seed in enumerate(simulation_seeds):
            if i % 25 == 0:
                print(f"{strategy}: simulation {i} currently running")

            sim_aircraft = copy.deepcopy(aircraft)
            sim_schedule = []

            for plane in sim_aircraft.values():
                sim_schedule.extend(plane.assigned_flights)

            metrics = run_simulation(sim_schedule, sim_aircraft, config, seed, airports=airports)

            simulation_result = metrics.summary()
            simulation_result["simulation_num"] = i
            simulation_result["recovery_strategy"] = strategy
            sim_results.append(simulation_result)

            flight_results.extend(collect_flight_results(sim_schedule, i, strategy))

    results_df = pd.DataFrame(sim_results)
    flights_df = pd.DataFrame(flight_results)

    return results_df, flights_df


def main():
    parser = argparse.ArgumentParser(description="Run Monte Carlo airline recovery experiments.")
    parser.add_argument("--runs", type=int, default=50, help="Number of paired Monte Carlo seeds")
    parser.add_argument("--days", type=int, default=7, help="Operating days per simulation")
    parser.add_argument("--storms", action="store_true", help="Enable correlated hub weather storms")
    parser.add_argument("--cancellations", action="store_true", help="Enable strategic cancellations")
    parser.add_argument("--passengers", action="store_true", help="Enable passenger misconnection tracking")
    parser.add_argument("--crew", action="store_true", help="Enable simplified FAR 117 crew duty limits")
    parser.add_argument(
        "--dist",
        choices=("uniform", "lognormal"),
        default="uniform",
        help="Delay sampling distribution",
    )
    args = parser.parse_args()

    cfg = Config(
        simulation_days=args.days,
        enable_hub_storms=args.storms,
        enable_cancellation_recovery=args.cancellations,
        enable_passenger_impact=args.passengers,
        enable_crew_constraints=args.crew,
        delay_distribution=args.dist,
    )
    results_df, flights_df = run_experiment(num_simulations=args.runs, config=cfg)

    results_df.to_csv("results/simulation_results.csv", index=False)
    flights_df.to_csv("results/flight_results.csv", index=False)

    print("Simulation complete.")
    print(f"{len(results_df)} simulations")
    print(f"{len(flights_df)} flight records")
    print("\nPaired comparison vs baseline (total_delay_minutes):")
    print(paired_strategy_comparison(results_df, metric="total_delay_minutes", baseline="none").to_string(index=False))


if __name__ == "__main__":
    main()