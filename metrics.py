from dataclasses import dataclass


@dataclass
class SimulationMetrics:
    total_flights: int = 0
    completed: int = 0
    cancelled: int = 0

    total_delay_minutes: int = 0
    max_delay: int = 0

    weather_delay_minutes: int = 0
    gate_delay_minutes: int = 0
    maintenance_delay_minutes: int = 0
    propagated_delay_minutes: int = 0
    pushed_overnight_minutes: int = 0
    storm_affected_flights: int = 0

    recovery_opportunities: int = 0
    reserve_activations: int = 0
    aircraft_swaps: int = 0
    cyclical_aircraft_swaps: int = 0
    optimized_recoveries: int = 0
    ml_proactive_triggers: int = 0
    reserve_reposition_count: int = 0
    reserve_reposition_minutes: int = 0
    recovered_delay_minutes: int = 0

    # Operational costs (USD)
    delay_cost: float = 0.0
    ferry_cost: float = 0.0
    cancellation_cost: float = 0.0
    swap_cost: float = 0.0

    @property
    def total_operating_cost(self) -> float:
        return self.delay_cost + self.ferry_cost + self.cancellation_cost + self.swap_cost

    def add_delay(self, delay_type, minutes):
        self.total_delay_minutes += minutes

        if delay_type == "weather":
            self.weather_delay_minutes += minutes
        elif delay_type == "gate":
            self.gate_delay_minutes += minutes
        elif delay_type == "maintenance":
            self.maintenance_delay_minutes += minutes
        elif delay_type == "propagated":
            self.propagated_delay_minutes += minutes
        elif delay_type == "overnight":
            self.pushed_overnight_minutes += minutes

    def compute_costs(self, config):
        self.delay_cost = self.total_delay_minutes * config.delay_cost_per_minute
        self.ferry_cost = self.reserve_reposition_minutes * config.ferry_cost_per_minute
        self.cancellation_cost = self.cancelled * config.cancellation_penalty
        swap_count = self.aircraft_swaps + self.cyclical_aircraft_swaps
        self.swap_cost = swap_count * config.swap_penalty_cost

    def summary(self):
        average_delay = (
            self.total_delay_minutes / self.total_flights
            if self.total_flights
            else 0
        )

        return {
            "total_flights": self.total_flights,
            "completed": self.completed,
            "cancelled": self.cancelled,
            "total_delay_minutes": self.total_delay_minutes,
            "average_delay": round(average_delay, 2),
            "max_delay": self.max_delay,
            "weather_delay": self.weather_delay_minutes,
            "gate_delay": self.gate_delay_minutes,
            "maintenance_delay": self.maintenance_delay_minutes,
            "propagated_delay": self.propagated_delay_minutes,
            "overnight_delay": self.pushed_overnight_minutes,
            "storm_affected_flights": self.storm_affected_flights,
            "recovery_opportunities": self.recovery_opportunities,
            "reserve_activations": self.reserve_activations,
            "aircraft_swaps": self.aircraft_swaps,
            "cyclical_aircraft_swaps": self.cyclical_aircraft_swaps,
            "optimized_recoveries": self.optimized_recoveries,
            "ml_proactive_triggers": self.ml_proactive_triggers,
            "reserve_reposition_count": self.reserve_reposition_count,
            "reserve_reposition_minutes": self.reserve_reposition_minutes,
            "recovered_delay_minutes": self.recovered_delay_minutes,
            "delay_cost": round(self.delay_cost, 2),
            "ferry_cost": round(self.ferry_cost, 2),
            "cancellation_cost": round(self.cancellation_cost, 2),
            "swap_cost": round(self.swap_cost, 2),
            "total_operating_cost": round(self.total_operating_cost, 2),
        }

    def reset(self):
        self.total_flights = 0
        self.completed = 0
        self.cancelled = 0

        self.total_delay_minutes = 0
        self.max_delay = 0

        self.weather_delay_minutes = 0
        self.gate_delay_minutes = 0
        self.maintenance_delay_minutes = 0
        self.propagated_delay_minutes = 0
        self.pushed_overnight_minutes = 0
        self.storm_affected_flights = 0

        self.recovery_opportunities = 0
        self.reserve_activations = 0
        self.aircraft_swaps = 0
        self.cyclical_aircraft_swaps = 0
        self.optimized_recoveries = 0
        self.ml_proactive_triggers = 0
        self.reserve_reposition_count = 0
        self.reserve_reposition_minutes = 0
        self.recovered_delay_minutes = 0

        self.delay_cost = 0.0
        self.ferry_cost = 0.0
        self.cancellation_cost = 0.0
        self.swap_cost = 0.0