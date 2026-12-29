import heapq
from ortools.sat.python import cp_model


def _push_departure(state, flight):
    from classes import Event

    heapq.heappush(
        state.events,
        Event(
            time=flight.actual_departure,
            event_type="Departure",
            flight=flight,
        ),
    )


def _ferry_minutes(origin_code, dest_code, state):
    if origin_code == dest_code:
        return 0
    if not state.airports:
        return None
    origin = state.airports.get(origin_code)
    destination = state.airports.get(dest_code)
    if origin is None or destination is None:
        return None
    distance = origin.distance_to(destination)
    return round(distance / state.config.cruise_speed * 60) + state.config.taxi_buffer


class OptimizedRecovery:
    """Rolling-horizon aircraft recovery solver using Google OR-Tools CP-SAT.

    Jointly optimizes reserve activation, reserve ferry repositioning, pairwise
    swaps, and multi-aircraft cyclical swaps to minimize total expected cost:
        delay_cost + ferry_cost + swap_disruption_penalty.
    """

    def recover(self, event, delay, state):
        source_plane = state.fleet[event.flight.aircraft_id]
        source_flights = source_plane.assigned_flights[source_plane.next_flight_index:]
        if not source_flights:
            return False

        source_next = source_flights[0]
        target_origin = source_next.origin
        cfg = state.config

        # Build candidate active aircraft positioned at target_origin with Scheduled next leg
        active_candidates = [source_plane]
        other_active = []
        for plane in state.fleet.values():
            if plane is source_plane or plane.reserve:
                continue
            rem = plane.assigned_flights[plane.next_flight_index:]
            if not rem:
                continue
            nxt = rem[0]
            if plane.current_airport == target_origin and nxt.origin == target_origin and nxt.status == "Scheduled":
                slack = nxt.actual_departure - plane.available_time
                other_active.append((abs(slack), plane.tail_number, plane))

        other_active.sort(key=lambda item: (item[0], item[1]))
        for _, _, plane in other_active[: max(1, cfg.solver_max_candidates - 1)]:
            active_candidates.append(plane)

        # Include all unused reserve aircraft
        reserve_candidates = [
            plane
            for plane in sorted(state.fleet.values(), key=lambda p: p.tail_number)
            if plane.reserve and not plane.assigned_flights
        ]

        all_aircraft = active_candidates + reserve_candidates
        rotations = [
            (plane.tail_number, plane.assigned_flights[plane.next_flight_index:])
            for plane in active_candidates
        ]

        # Build CP-SAT model
        model = cp_model.CpModel()
        x = {}
        arc_meta = {}

        for a_idx, plane in enumerate(all_aircraft):
            for r_idx, (owner_tail, flights) in enumerate(rotations):
                first_flight = flights[0]
                if plane.reserve:
                    ferry = _ferry_minutes(plane.current_airport, first_flight.origin, state)
                    if ferry is None:
                        continue
                    ready = plane.available_time + ferry + (cfg.turn_time if ferry > 0 else 0)
                else:
                    if plane.current_airport != first_flight.origin:
                        continue
                    ferry = 0
                    ready = plane.available_time

                proj_delay = max(0, ready - first_flight.scheduled_departure)
                is_swap = plane.tail_number != owner_tail
                cost = (
                    proj_delay * cfg.delay_cost_per_minute
                    + ferry * cfg.ferry_cost_per_minute
                    + (cfg.swap_penalty_cost if is_swap else 0.0)
                )
                int_cost = int(round(cost))
                var = model.NewBoolVar(f"x_{a_idx}_{r_idx}")
                x[(a_idx, r_idx)] = var
                arc_meta[(a_idx, r_idx)] = (ferry, ready, proj_delay, is_swap, int_cost)

        # Constraint 1: every active rotation must be covered by exactly one aircraft
        for r_idx in range(len(rotations)):
            vars_for_r = [x[(a_idx, r_idx)] for a_idx in range(len(all_aircraft)) if (a_idx, r_idx) in x]
            if not vars_for_r:
                return False
            model.Add(sum(vars_for_r) == 1)

        # Constraint 2: each aircraft covers at most one rotation
        for a_idx in range(len(all_aircraft)):
            vars_for_a = [x[(a_idx, r_idx)] for r_idx in range(len(rotations)) if (a_idx, r_idx) in x]
            if vars_for_a:
                model.Add(sum(vars_for_a) <= 1)

        # Objective: minimize total recovery cost
        model.Minimize(sum(var * arc_meta[key][4] for key, var in x.items()))

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = cfg.solver_time_limit_seconds
        solver.parameters.num_search_workers = 1
        status = solver.Solve(model)

        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return False

        # Check whether the optimal solution actually changes anything vs status quo
        assignments = {}
        changed_rotations = []
        for (a_idx, r_idx), var in x.items():
            if solver.Value(var) == 1:
                plane = all_aircraft[a_idx]
                owner_tail, _ = rotations[r_idx]
                assignments[r_idx] = (a_idx, plane, arc_meta[(a_idx, r_idx)])
                if plane.tail_number != owner_tail:
                    changed_rotations.append(r_idx)

        if not changed_rotations:
            return False

        # Compute baseline status-quo delay for the source rotation
        status_quo_delay = max(0, source_plane.available_time - source_next.scheduled_departure)
        new_source_delay = assignments[0][2][2]
        delay_saved = max(0, status_quo_delay - new_source_delay)

        # Require strictly positive operational benefit over status quo
        if status_quo_delay <= new_source_delay and len(changed_rotations) == 1:
            return False

        # Remove queued departure events for any rotation whose owner changed
        affected_flight_ids = {
            id(rotations[r_idx][1][0]) for r_idx in changed_rotations
        }
        state.events = [
            ev
            for ev in state.events
            if not (ev.event_type == "Departure" and id(ev.flight) in affected_flight_ids)
        ]
        heapq.heapify(state.events)

        # Track owners that gave away their rotation without receiving a new one
        assigned_aircraft_tails = {assignments[r_idx][1].tail_number for r_idx in assignments}
        for r_idx in changed_rotations:
            owner_tail = rotations[r_idx][0]
            if owner_tail not in assigned_aircraft_tails:
                owner_plane = state.fleet[owner_tail]
                owner_plane.assigned_flights = owner_plane.assigned_flights[:owner_plane.next_flight_index]

        # Apply new assignments
        used_reserve = False
        used_swap = False
        for r_idx in changed_rotations:
            _, plane, (ferry, ready, proj_delay, _, _) = assignments[r_idx]
            flights = rotations[r_idx][1]
            first_flight = flights[0]

            if plane.reserve:
                used_reserve = True
                plane.current_airport = first_flight.origin
                plane.available_time = ready
                action = "optimized_reserve_reposition" if ferry > 0 else "optimized_reserve"
                state.metrics.reserve_activations += 1
                if ferry > 0:
                    state.metrics.reserve_reposition_count += 1
                    state.metrics.reserve_reposition_minutes += ferry
            else:
                used_swap = True
                action = "optimized_swap"

            plane.assigned_flights = flights
            plane.next_flight_index = 0

            # If the newly assigned aircraft is later than scheduled, adjust the first leg safely
            extra_wait = max(0, ready - first_flight.actual_departure)
            if extra_wait > 0:
                first_flight.actual_departure += extra_wait
                first_flight.actual_arrival += extra_wait
                first_flight.propagated_delay += extra_wait
                state.metrics.add_delay("propagated", extra_wait)

            for f_idx, flight in enumerate(flights):
                flight.aircraft_id = plane.tail_number
                flight.recovery_applied = True
                flight.recovery_action = action
                flight.recovery_aircraft_id = plane.tail_number
                flight.recovery_reposition_minutes = ferry if f_idx == 0 else 0

            _push_departure(state, first_flight)

        if used_swap:
            state.metrics.aircraft_swaps += 1
        state.metrics.optimized_recoveries += 1
        state.metrics.recovered_delay_minutes += delay_saved
        return True
