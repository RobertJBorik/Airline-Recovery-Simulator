from dataclasses import dataclass


@dataclass
class Config:
    # Recovery
    recovery_strategy: str = "none"
    recovery_threshold_minutes: int = 30
    enable_cancellation_recovery: bool = False
    max_cancel_delay_minutes: int = 240
    ml_risk_threshold: float = 0.65

    # OR-Tools solver settings
    solver_time_limit_seconds: float = 0.25
    solver_max_candidates: int = 10

    # Simulation
    simulation_days: int = 7
    day_minutes: int = 1440

    # Daily Operations
    operating_day_start: int = 360       # 06:00
    operating_day_end: int = 1320        # 22:00

    # Aircraft Operations
    turn_time: int = 45                  # minutes between flights

    # Delay distribution: "uniform" (legacy) or "lognormal"
    delay_distribution: str = "uniform"

    # Delay probabilities
    weather_delay_probability: float = 0.05
    gate_delay_probability: float = 0.08
    maintenance_probability: float = 0.01

    # Delay ranges (minutes)
    weather_delay_min: int = 15
    weather_delay_max: int = 60

    gate_delay_min: int = 5
    gate_delay_max: int = 25

    maintenance_delay_min: int = 30
    maintenance_delay_max: int = 120

    # Correlated hub weather storms (disabled by default for backwards compatibility)
    enable_hub_storms: bool = False
    hub_storm_probability: float = 0.25
    hub_storm_duration_min: int = 90
    hub_storm_duration_max: int = 240
    hub_storm_delay_min: int = 25
    hub_storm_delay_max: int = 90

    # Operational cost model (USD)
    delay_cost_per_minute: float = 75.0
    ferry_cost_per_minute: float = 110.0
    cancellation_penalty: float = 15000.0
    swap_penalty_cost: float = 400.0

    # Passenger impact model (optional; disabled by default for backwards compat)
    enable_passenger_impact: bool = False
    default_seat_capacity: int = 150
    default_load_factor: float = 0.85
    connecting_passenger_fraction: float = 0.35
    misconnect_delay_threshold: int = 30        # arrival delay causing missed hub connections
    misconnect_rebook_delay_minutes: int = 120  # average wait for rebooked passengers
    misconnect_cost_per_passenger: float = 250.0

    # Simplified FAR Part 117 crew duty limits (optional)
    enable_crew_constraints: bool = False
    max_crew_duty_minutes: int = 660            # 11-hour daily Flight Duty Period (FDP)
    crew_swap_delay_minutes: int = 45           # reserve crew call-in delay
    crew_violation_penalty: float = 2500.0      # cost per reserve crew call-in

    # Tactical delay-save levers (quick-turn & block-time speed-up)
    quick_turn_minutes: int = 30                # compressed turn time vs standard 45 min
    quick_turn_cost: float = 600.0              # priority ground handling fee
    max_speedup_minutes: int = 15               # max block-time compression per flight
    speedup_fuel_cost_per_minute: float = 40.0  # extra fuel burn cost per minute saved

    random_seed: int = 42

    # Scheduler Weights
    cruise_speed = 400  # mph
    taxi_buffer = 15    # mins
    ROUTE_WEIGHT_MULTIPLIER = 5
    HUB_BONUS = {"major": 40, "medium": 20, "small": 5}
    AIRPORT_CAPACITY = {"major": 12, "medium": 8, "small": 5}
    BASE_RETURN_BONUS = 30
    ENROUTE_PENALTY = 50
    AIRPORT_CONGESTION_PENALTY = 5
    RECENT_ROUTE_PENALTY = 50
    FLIGHT_TIME_PENALTY = 0.1
    RETURN_HOME_WINDOW = 180
    ROUTE_COVERAGE_PENALTY = 20
    ROUTE_COVERAGE_BONUS = 40

    @property
    def operating_day_length(self):
        return self.operating_day_end - self.operating_day_start