"""Tactical airline delay-save recovery policies.

Models real Operations Control Center (OCC) levers:
- QuickTurnRecovery: Priority ground handling compressing turnaround time.
- SpeedUpRecovery: Block-time compression (higher Cost Index cruise speed).
- HybridRecovery: Stacks quick-turn + OR-Tools CP-SAT + block-time speed-up.
"""

from __future__ import annotations

import heapq

from helper import get_next_day_start


def _apply_overnight_curfew_and_push(next_flight, state):
    """Apply the same operating-day curfew rules as events.process_arrival, then enqueue."""
    from classes import Event

    cfg = state.config
    current_day = next_flight.actual_departure // cfg.day_minutes
    current_day_start = current_day * cfg.day_minutes + cfg.operating_day_start
    current_day_end = current_day * cfg.day_minutes + cfg.operating_day_end

    if next_flight.actual_departure < current_day_start:
        pre = next_flight.actual_departure
        flight_dur = next_flight.actual_arrival - next_flight.actual_departure
        next_flight.actual_departure = current_day_start
        next_flight.actual_arrival = current_day_start + flight_dur
        overnight = next_flight.actual_departure - pre
        next_flight.overnight_delay += overnight
        state.metrics.add_delay("overnight", overnight)
    elif next_flight.actual_departure > current_day_end:
        pre = next_flight.actual_departure
        flight_dur = next_flight.actual_arrival - next_flight.actual_departure
        next_flight.actual_departure = get_next_day_start(next_flight.actual_departure, cfg)
        next_flight.actual_arrival = next_flight.actual_departure + flight_dur
        overnight = next_flight.actual_departure - pre
        next_flight.overnight_delay += overnight
        state.metrics.add_delay("overnight", overnight)

    heapq.heappush(
        state.events,
        Event(
            time=next_flight.actual_departure,
            event_type="Departure",
            flight=next_flight,
        ),
    )


def apply_quick_turn(plane, next_flight, delay, state) -> int:
    """Compress turnaround time toward config.quick_turn_minutes.

    Returns the number of minutes saved (0 if no compression is possible).
    """
    cfg = state.config
    max_turn_saving = max(0, cfg.turn_time - cfg.quick_turn_minutes)
    saved = min(delay, max_turn_saving)
    if saved <= 0:
        return 0

    plane.available_time = max(
        next_flight.actual_departure,
        plane.available_time - saved,
    )
    next_flight.quick_turn_applied = True
    next_flight.recovery_applied = True
    next_flight.recovery_action = "quick_turn"
    state.metrics.quick_turns_used += 1
    state.metrics.recovered_delay_minutes += saved
    return saved


def compute_speedup_saving(flight, delay, state) -> int:
    """Calculate feasible block-time compression (up to ~15% of flight time, capped)."""
    if delay <= 0:
        return 0
    max_pct_saving = int(round(flight.flight_time * 0.15))
    cap = min(state.config.max_speedup_minutes, max_pct_saving)
    return max(0, min(delay, cap))


class QuickTurnRecovery:
    """Compresses ground turnaround time from standard 45 min down to 30 min."""

    def recover(self, event, delay, state):
        plane = state.fleet[event.flight.aircraft_id]
        if plane.next_flight_index >= len(plane.assigned_flights):
            return False
        next_flight = plane.assigned_flights[plane.next_flight_index]
        saved = apply_quick_turn(plane, next_flight, delay, state)
        if saved <= 0:
            return False

        remaining_delay = max(0, plane.available_time - next_flight.actual_departure)
        next_flight.actual_departure += remaining_delay
        next_flight.actual_arrival += remaining_delay
        if remaining_delay > 0:
            next_flight.propagated_delay += remaining_delay
            state.metrics.add_delay("propagated", remaining_delay)
        _apply_overnight_curfew_and_push(next_flight, state)
        return True


class SpeedUpRecovery:
    """Flies delayed legs faster (higher Cost Index) to recover up to 15 min airborne."""

    def recover(self, event, delay, state):
        plane = state.fleet[event.flight.aircraft_id]
        if plane.next_flight_index >= len(plane.assigned_flights):
            return False
        next_flight = plane.assigned_flights[plane.next_flight_index]
        saving = compute_speedup_saving(next_flight, delay, state)
        if saving <= 0:
            return False

        next_flight.actual_departure += delay
        next_flight.actual_arrival += delay - saving
        next_flight.propagated_delay += delay
        state.metrics.add_delay("propagated", delay)

        next_flight.speedup_minutes_saved += saving
        next_flight.recovery_applied = True
        next_flight.recovery_action = "speed_up"
        state.metrics.speedup_events += 1
        state.metrics.speedup_minutes_saved += saving
        state.metrics.recovered_delay_minutes += saving
        _apply_overnight_curfew_and_push(next_flight, state)
        return True


class HybridRecovery:
    """Stacked OCC recovery: Quick-Turn + OR-Tools CP-SAT + airborne Speed-Up.

    First attempts full aircraft recovery via OR-Tools CP-SAT. If a delay remains
    (or CP-SAT keeps the status quo), applies quick-turn compression and airborne
    speed-up to shave remaining delay minutes.
    """

    def __init__(self):
        from recovery.optimizer import OptimizedRecovery

        self.optimizer = OptimizedRecovery()

    def recover(self, event, delay, state):
        # 1. Try global OR-Tools optimization first (reserves + swaps + cycles)
        if self.optimizer.recover(event, delay, state):
            return True

        plane = state.fleet[event.flight.aircraft_id]
        if plane.next_flight_index >= len(plane.assigned_flights):
            return False
        next_flight = plane.assigned_flights[plane.next_flight_index]

        # 2. Apply quick-turn ground handling compression
        qt_saved = apply_quick_turn(plane, next_flight, delay, state)
        remaining_delay = max(0, plane.available_time - next_flight.actual_departure)

        # 3. Apply airborne speed-up if delay still remains
        su_saved = compute_speedup_saving(next_flight, remaining_delay, state)
        if qt_saved == 0 and su_saved == 0:
            return False

        next_flight.actual_departure += remaining_delay
        next_flight.actual_arrival += remaining_delay - su_saved
        if remaining_delay > 0:
            next_flight.propagated_delay += remaining_delay
            state.metrics.add_delay("propagated", remaining_delay)

        if su_saved > 0:
            next_flight.speedup_minutes_saved += su_saved
            state.metrics.speedup_events += 1
            state.metrics.speedup_minutes_saved += su_saved
            state.metrics.recovered_delay_minutes += su_saved
            next_flight.recovery_action = (
                "quick_turn+speed_up" if qt_saved > 0 else "speed_up"
            )
        next_flight.recovery_applied = True
        _apply_overnight_curfew_and_push(next_flight, state)
        return True
