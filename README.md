# Airline Operations Recovery Simulator

An event-driven airline operations, **Operations Research (`OR-Tools`)**, **Machine Learning**, and **Monte Carlo simulation** platform modeling delay propagation, correlated hub storms, and recovery policies across a 20-airport, 40-aircraft network.

Live dashboard: https://airline-recovery-simulator.streamlit.app/

## Architecture

```mermaid
flowchart LR
    D["data/*.json<br/>(20 airports, 40 aircraft, 64 routes)"] --> S["scheduler.py<br/>Multi-day rotations"]
    S --> SIM["simulation.py + events.py<br/>Discrete-event engine + Hub storms"]
    SIM --> REC["recovery/<br/>Heuristics + OR-Tools CP-SAT + ML"]
    REC --> MET["metrics.py + analysis.py<br/>Costs + Paired t-test / Wilcoxon / 95% CI"]
    SIM --> ML["ml/delay_predictor.py<br/>Cascade risk classifier"]
    MET --> UI["dashboard.py (Streamlit)<br/>Overview · Create · Ops Copilot · Replay · Data"]
    ML --> UI
```

## Key Capabilities

1. **Schedule Generator (`scheduler.py`)**
   - Builds multi-day aircraft rotations from `data/`, holding reserve aircraft aside for disruption recovery.
2. **Event-Driven Simulation (`simulation.py`, `events.py`)**
   - Runs paired-seed Monte Carlo experiments with weather, gate, and maintenance disruptions.
   - Optional **correlated hub weather storms** (`enable_hub_storms=True`) delaying all departures at stormed hubs within multi-hour windows.
   - Supports **uniform** and **lognormal** (heavy-tailed) delay distributions.
   - Optional **strategic cancellation recovery** preserving flight conservation (`completed + cancelled == total_flights`) and spatial continuity.
   - Operational cost KPIs in USD (`delay_cost`, `ferry_cost`, `cancellation_cost`, `swap_cost`, `total_operating_cost`).
3. **10 Recovery Policies (`recovery/`)**
   - `none`: Baseline with no intervention.
   - `activateReserve`: Deploys an idle reserve already at the disrupted origin.
   - `activateReserveReposition`: Ferries an idle reserve from another airport using great-circle distance + turnaround time.
   - `aircraftSwap`: Pairwise swap of remaining rotations between two aircraft at the origin.
   - `cyclicalAircraftSwap`: Deterministic search for feasible 3- or 4-aircraft rotation cycles.
   - `quickTurn`: Priority ground handling compressing turnaround time from 45 min to 30 min (\$600/turn).
   - `speedUpRecovery`: Airborne block-time compression (higher Cost Index cruise speed) saving up to 15 min per delayed leg (\$40/min extra fuel).
   - `optimizedRecovery`: Rolling-horizon **Google `OR-Tools` CP-SAT** optimizer jointly weighing reserve activation, reserve ferry repositioning, pairwise swaps, and multi-aircraft cycles to minimize total cost.
   - `proactiveML`: Uses the trained cascade delay risk predictor to trigger `optimizedRecovery` before a delay crosses the static 30-minute threshold.
   - `hybridRecovery`: Stacks **OR-Tools CP-SAT + Quick-Turn + Speed-Up**.
4. **Passenger & Crew Impact (`events.py`, `metrics.py`)**
   - Tracks booked passengers (~85% load factor), passenger delay minutes, and **missed hub connections** (with rebooking delay & cost penalty) when `enable_passenger_impact=True`.
   - Tracks simplified **FAR Part 117 daily Flight Duty Period (FDP)** limits (11-hour cap with reserve crew call-in delay & cost) when `enable_crew_constraints=True`.
5. **Paired Statistical Analysis (`analysis.py`)**
   - Computes 95% confidence intervals, paired *t*-test and Wilcoxon signed-rank *p*-values, and Cohen's *d* effect sizes across paired simulation seeds.
6. **ML Cascade Risk Predictor (`ml/delay_predictor.py`)**
   - Trains a `LogisticRegression` baseline and `HistGradientBoostingClassifier` on rotation-ordered, leakage-free pre-departure features to predict `propagated_delay >= 30 min`.
7. **Ops What-If Copilot (`copilot/tools.py`, `dashboard_tabs/copilot.py`)**
   - Tool-using natural-language interface inside the dashboard that runs live scenarios, queries paired statistical tables, summarizes storm impact, and reports ML evaluation metrics directly from computed outputs (works offline with no API key).

## Benchmark Results (Hub Storms + Lognormal Delays + Passengers + Crew)

15 paired Monte Carlo seeds × 5 operating days × 10 strategies (`enable_hub_storms=True`, `hub_storm_probability=0.30`, `delay_distribution="lognormal"`, `enable_passenger_impact=True`, `enable_crew_constraints=True`):

| Strategy | Mean Delay (min) | vs. `none` | Paired *t*-test *p* | Mean Cost (USD) | Avg Missed Connections |
|---|---:|---:|---:|---:|---:|
| **`hybridRecovery`** | **31,103** | **−79.9%** | `<0.000001` | **\$5,693,759** | **10,224** |
| `quickTurn` | 41,509 | −73.2% | `<0.000001` | \$8,043,180 | 16,788 |
| `speedUpRecovery` | 67,764 | −56.2% | `<0.000001` | \$10,964,588 | 20,823 |
| **`optimizedRecovery` (OR-Tools)** | **105,849** | **−31.6%** | `0.000001` | **\$14,618,080** | **24,951** |
| `proactiveML` | 105,961 | −31.5% | `0.000001` | \$14,632,454 | 24,975 |
| `activateReserve` | 144,307 | −6.8% | `0.000086` | \$18,286,172 | 28,134 |
| `activateReserveReposition` | 144,359 | −6.7% | `0.000014` | \$18,313,436 | 28,083 |
| `aircraftSwap` | 154,370 | −0.2% | `0.082870` | \$19,394,615 | 29,517 |
| `cyclicalAircraftSwap` | 154,488 | −0.2% | `0.164402` | \$19,406,368 | 29,529 |
| `none` (baseline) | 154,748 | 0.0% | — | \$19,431,820 | 29,553 |

> **Engineering insight:** Small per-leg tactical saves (15 min via quick-turn or airborne speed-up) compound dramatically in a tightly rotated network by breaking domino cascades *before* they trigger overnight curfews. In production, ground-crew capacity limits and ATC slot restrictions would cap how frequently quick-turns and speed-ups can be deployed.

Raw output saved in `results/benchmark_storm_results.csv`.

## ML Cascade Risk Predictor

Evaluated on 8,000 held-out flight legs (`positive_rate = 20.8%`, `threshold = 30 min`):

| Model | ROC-AUC | PR-AUC | F1 |
|---|---:|---:|---:|
| `logistic_regression` (baseline) | 0.9862 | 0.9327 | 0.8895 |
| `hist_gradient_boosting` (best) | 1.0000 | 0.9999 | 0.9928 |

> **Note:** On synthetic simulation data, prior-leg `incoming_delay_minutes` strongly determines next-leg propagation delay because turnaround slack is nearly deterministic. With real-world BTS data (stochastic turn times, crew swaps, ATC holds), removing or perturbing that feature yields a harder forecasting task.

## Setup, CLI & Tests

```bash
python -m pip install -r requirements.txt

# Run unit tests (simulation, recovery strategies, OR-Tools solver, stats, copilot)
pytest -v

# Run a Monte Carlo experiment (optional flags for storms, cancellations, lognormal)
python main.py --runs 20 --days 5 --storms --dist lognormal

# Launch the interactive 5-tab Streamlit dashboard
streamlit run dashboard.py
```

### Dashboard Workspaces
- **Overview:** KPIs, operating cost, delay comparison with 95% CI error bars, paired significance table, and ML metrics.
- **Create simulation:** Configure operating horizon, hub storms, lognormal vs. uniform delays, cancellation recovery, and run any single or all 7 strategies.
- **Ops Copilot:** Ask natural-language what-if questions backed by live simulation and statistical tools.
- **Network replay:** Animated aircraft movement across airports for a selected run.
- **Data & downloads:** Filter and export flight-level and simulation-summary CSVs.
