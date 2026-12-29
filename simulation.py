import heapq
import random
from recovery.manager import RecoveryManager
from classes import Event, SimulationState
from metrics import SimulationMetrics
from events import process_event


def generate_hub_storms(airports, config, simulation_seed):
    """Deterministically generate correlated weather storm windows for hub airports.

    Returns a dict mapping airport_code -> list of (start_min, end_min, delay_minutes).
    """
    if not config.enable_hub_storms or not airports:
        return {}

    storm_rng = random.Random(f"{simulation_seed}:hub_storms")
    storms = {}

    for code, airport in sorted(airports.items()):
        if airport.hub_size not in ("major", "medium"):
            continue
        airport_windows = []
        for day in range(config.simulation_days):
            if storm_rng.random() < config.hub_storm_probability:
                day_start = day * config.day_minutes + config.operating_day_start
                day_end = day * config.day_minutes + config.operating_day_end
                duration = storm_rng.randint(
                    config.hub_storm_duration_min, config.hub_storm_duration_max
                )
                latest_start = max(day_start, day_end - duration)
                start = storm_rng.randint(day_start, latest_start)
                end = min(day_end, start + duration)
                severity = storm_rng.randint(
                    config.hub_storm_delay_min, config.hub_storm_delay_max
                )
                airport_windows.append((start, end, severity))
        if airport_windows:
            storms[code] = airport_windows

    return storms


def build_event_queue(fleet):
    events = []

    for plane in fleet.values():
        if not plane.assigned_flights:
            continue

        first_flight = plane.assigned_flights[0]
        heapq.heappush(
            events,
            Event(
                time=first_flight.scheduled_departure,
                event_type="Departure",
                flight=first_flight,
            ),
        )

    return events


def run_simulation(schedule, fleet, config, simulation_seed, airports=None):
    state = SimulationState(
        flights=schedule,
        fleet=fleet,
        events=[],
        metrics=SimulationMetrics(),
        config=config,
        recovery_manager=RecoveryManager(config.recovery_strategy),
        simulation_seed=simulation_seed,
        airports=airports,
        storm_windows=generate_hub_storms(airports, config, simulation_seed),
    )

    reset_simulation(state)
    state.events.extend(build_event_queue(state.fleet))

    while state.events:
        event = heapq.heappop(state.events)
        process_event(event, state)

    state.metrics.compute_costs(config)
    return state.metrics


def reset_simulation(state):
    for flight in state.flights:
        flight.reset()

    for plane in state.fleet.values():
        plane.reset(state.config)

    state.events.clear()
    state.metrics.reset()
    state.metrics.total_flights = len(state.flights)