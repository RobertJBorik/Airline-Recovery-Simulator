import heapq
import math
import random

from classes import Event, SimulationState
from helper import get_next_day_start


def _draw_delay(rng, low, high, distribution):
    """Draw a delay in minutes bounded to [low, high] using uniform or lognormal sampling."""
    if high <= low:
        return int(low)
    if distribution == "lognormal":
        # Calibrate lognormal so most draws sit in the lower half with a realistic right tail
        span = high - low
        mean_target = max(1.0, span * 0.35)
        sigma = 0.65
        mu = math.log(mean_target) - 0.5 * sigma * sigma
        sample = rng.lognormvariate(mu, sigma)
        return int(min(high, max(low, round(low + sample))))
    return rng.randint(low, high)


def get_active_storm_delay(state, airport_code, departure_time):
    """Return storm delay penalty (minutes) if airport is inside a storm window at departure_time."""
    windows = state.storm_windows.get(airport_code)
    if not windows:
        return 0
    for start, end, severity in windows:
        if start <= departure_time <= end:
            return severity
    return 0


def process_event(event, state):
    if event.event_type == "Departure":
        process_departure(event, state)
    elif event.event_type == "Arrival":
        process_arrival(event, state)


def process_departure(event, state):
    flight = event.flight
    if flight.status == "Cancelled":
        return

    flight_rng = random.Random(f"{state.simulation_seed}:{flight.flight_id}")
    total_delay = 0
    dist = state.config.delay_distribution

    # Correlated hub storm delay (affects all departures from a stormed hub window)
    storm_penalty = get_active_storm_delay(state, flight.origin, flight.actual_departure)
    if storm_penalty > 0:
        jitter = flight_rng.randint(-5, 10)
        delay = max(10, storm_penalty + jitter)
        flight.weather_delay += delay
        flight.storm_affected = True
        total_delay += delay
        state.metrics.add_delay("weather", delay)
        state.metrics.storm_affected_flights += 1
    # Independent weather delay
    elif flight_rng.random() < state.config.weather_delay_probability:
        delay = _draw_delay(
            flight_rng,
            state.config.weather_delay_min,
            state.config.weather_delay_max,
            dist,
        )
        flight.weather_delay += delay
        total_delay += delay
        state.metrics.add_delay("weather", delay)

    # Gate delay
    if flight_rng.random() < state.config.gate_delay_probability:
        delay = _draw_delay(
            flight_rng,
            state.config.gate_delay_min,
            state.config.gate_delay_max,
            dist,
        )
        flight.gate_delay += delay
        total_delay += delay
        state.metrics.add_delay("gate", delay)

    # Maintenance delay
    if flight_rng.random() < state.config.maintenance_probability:
        delay = _draw_delay(
            flight_rng,
            state.config.maintenance_delay_min,
            state.config.maintenance_delay_max,
            dist,
        )
        flight.maintenance_delay += delay
        total_delay += delay
        state.metrics.add_delay("maintenance", delay)

    # Update actual times
    flight.actual_departure += total_delay
    flight.actual_arrival += total_delay
    flight.status = "Departed"

    heapq.heappush(
        state.events,
        Event(time=flight.actual_arrival, event_type="Arrival", flight=flight),
    )


def _cancel_flight_and_advance(plane, next_flight, reason, state):
    """Cancel next_flight and advance past any legs that break spatial continuity."""
    next_flight.cancel(reason)
    next_flight.recovery_applied = True
    next_flight.recovery_action = "cancellation"
    state.metrics.cancelled += 1
    plane.next_flight_index += 1

    while plane.next_flight_index < len(plane.assigned_flights):
        following = plane.assigned_flights[plane.next_flight_index]
        if following.origin == plane.current_airport:
            delay = max(0, plane.available_time - following.actual_departure)
            following.actual_departure += delay
            following.actual_arrival += delay
            if delay > 0:
                following.propagated_delay += delay
                state.metrics.add_delay("propagated", delay)
            heapq.heappush(
                state.events,
                Event(following.actual_departure, "Departure", following),
            )
            return
        following.cancel("position_break")
        following.recovery_applied = True
        following.recovery_action = "cancellation"
        state.metrics.cancelled += 1
        plane.next_flight_index += 1


def process_arrival(event, state):
    flight = event.flight
    if flight.aircraft_id is None or flight.aircraft_id not in state.fleet:
        return
    plane = state.fleet[flight.aircraft_id]

    plane.current_airport = flight.destination
    plane.available_time = flight.actual_arrival + state.config.turn_time

    flight.status = "Completed"
    state.metrics.completed += 1
    state.metrics.max_delay = max(state.metrics.max_delay, flight.delay_minutes)

    # Passenger impact (load factor + hub misconnections)
    if state.config.enable_passenger_impact:
        pax = max(1, int(round(flight.seat_capacity * state.config.default_load_factor)))
        flight.booked_passengers = pax
        state.metrics.total_passengers_carried += pax
        arrival_delay = max(0, flight.actual_arrival - flight.scheduled_arrival)
        pax_delay = pax * arrival_delay
        dest_airport = state.airports.get(flight.destination) if state.airports else None
        is_hub = dest_airport is not None and dest_airport.hub_size in ("major", "medium")
        if is_hub and arrival_delay >= state.config.misconnect_delay_threshold:
            missed = int(round(pax * state.config.connecting_passenger_fraction))
            flight.missed_connections = missed
            pax_delay += missed * state.config.misconnect_rebook_delay_minutes
            state.metrics.missed_connections += missed
        flight.passenger_delay_minutes = pax_delay
        state.metrics.passenger_delay_minutes += pax_delay

    # Simplified FAR Part 117 daily Flight Duty Period (FDP) check
    if state.config.enable_crew_constraints:
        duty_day = flight.actual_departure // state.config.day_minutes
        if duty_day != plane.current_duty_day:
            plane.current_duty_day = duty_day
            plane.daily_duty_minutes = 0
        plane.daily_duty_minutes += max(0, flight.actual_flight_time) + state.config.turn_time
        if plane.daily_duty_minutes > state.config.max_crew_duty_minutes:
            flight.crew_duty_exceeded = True
            plane.crew_violations += 1
            plane.daily_duty_minutes = 0  # reserve crew takes over fresh FDP
            plane.available_time += state.config.crew_swap_delay_minutes
            state.metrics.crew_duty_violations += 1

    plane.next_flight_index += 1

    if plane.next_flight_index >= len(plane.assigned_flights):
        return

    next_flight = plane.assigned_flights[plane.next_flight_index]
    if next_flight.status == "Cancelled":
        return

    delay = max(0, plane.available_time - next_flight.actual_departure)

    recovered = False
    should_try_recovery = delay >= state.config.recovery_threshold_minutes
    # Allow ML proactive policy to inspect flights even below the static threshold
    if not should_try_recovery and getattr(state.recovery_manager.policy, "is_proactive", False):
        should_try_recovery = state.recovery_manager.policy.should_trigger_proactively(
            event, delay, state
        )
        if should_try_recovery:
            state.metrics.ml_proactive_triggers += 1

    if should_try_recovery:
        state.metrics.recovery_opportunities += 1
        recovered = state.recovery_manager.recover(event, delay, state)

    if recovered:
        return

    # Optional strategic cancellation when delay is extreme and recovery failed
    if (
        state.config.enable_cancellation_recovery
        and delay >= state.config.max_cancel_delay_minutes
    ):
        _cancel_flight_and_advance(plane, next_flight, "excessive_delay", state)
        return

    next_flight.actual_departure += delay
    next_flight.actual_arrival += delay

    if delay > 0 and not recovered:
        next_flight.propagated_delay += delay
        state.metrics.add_delay("propagated", delay)

    current_day = next_flight.actual_departure // state.config.day_minutes
    current_day_start = (
        current_day * state.config.day_minutes
        + state.config.operating_day_start
    )
    current_day_end = (
        current_day * state.config.day_minutes
        + state.config.operating_day_end
    )

    if next_flight.actual_departure < current_day_start:
        pre_overnight_departure = next_flight.actual_departure
        next_flight.actual_departure = current_day_start
        next_flight.actual_arrival = (
            next_flight.actual_departure + next_flight.flight_time
        )

        overnight_delay = next_flight.actual_departure - pre_overnight_departure
        next_flight.overnight_delay += overnight_delay
        state.metrics.add_delay("overnight", overnight_delay)
    elif next_flight.actual_departure > current_day_end:
        pre_overnight_departure = next_flight.actual_departure
        next_flight.actual_departure = get_next_day_start(
            next_flight.actual_departure, state.config
        )
        next_flight.actual_arrival = (
            next_flight.actual_departure + next_flight.flight_time
        )

        overnight_delay = next_flight.actual_departure - pre_overnight_departure
        next_flight.overnight_delay += overnight_delay
        state.metrics.add_delay("overnight", overnight_delay)

    heapq.heappush(
        state.events,
        Event(next_flight.actual_departure, "Departure", next_flight),
    )
