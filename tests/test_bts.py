import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bts.calibrate import calibrate_dataframe, read_bts_file
from bts.load_schedule import build_fleet_from_bts, parse_hhmm_to_minutes
from config import Config
from simulation import run_simulation


SAMPLE_TSV = "\n".join(
    [
        "Year\tQuarter\tMonth\tDayofMonth\tDayOfWeek\tFlightDate\tReporting_Airline\tTail_Number\tFlight_Number_Reporting_Airline\tOrigin\tDest\tCRSDepTime\tCRSArrTime\tDepDelayMinutes\tArrDelayMinutes\tCancelled\tCancellationCode\tDiverted\tCRSElapsedTime\tActualElapsedTime\tAirTime\tTaxiOut\tTaxiIn\tDistance\tCarrierDelay\tWeatherDelay\tNASDelay\tSecurityDelay\tLateAircraftDelay\tRouteKey",
        "2019\t1\t1\t1\t2\t1/1/2019\tWN\tN297WN\t1959\tABQ\tBWI\t0930\t1500\t0\t0\t0\t\t0\t210\t192\t173\t15\t4\t1670\t0\t0\t0\t0\t0\tABQ-BWI",
        "2019\t1\t1\t1\t2\t1/1/2019\tWN\tN7811F\t45\tABQ\tDAL\t1410\t1650\t20\t50\t0\t\t0\t100\t130\t77\t49\t4\t580\t7\t0\t30\t0\t13\tABQ-DAL",
        "2019\t1\t1\t1\t2\t1/1/2019\tWN\tN7811F\t46\tDAL\tABQ\t1800\t1905\t0\t0\t0\t\t0\t125\t120\t95\t15\t10\t580\t0\t0\t0\t0\t0\tDAL-ABQ",
    ]
)


def test_parse_hhmm_to_minutes():
    assert parse_hhmm_to_minutes("0930") == 570
    assert parse_hhmm_to_minutes(930) == 570
    assert parse_hhmm_to_minutes("1410") == 850
    assert parse_hhmm_to_minutes(2400) == 1440


def test_read_bts_tsv_and_calibrate_directional_routes(tmp_path):
    sample_path = tmp_path / "wn_sample.tsv"
    sample_path.write_text(SAMPLE_TSV, encoding="utf-8")

    df = read_bts_file(sample_path)
    assert len(df) == 3

    summary = calibrate_dataframe(df, top_airports=10, min_route_flights=1)
    assert summary["years"] == [2019]
    assert summary["carriers"] == ["WN"]
    assert summary["completed_rows"] == 3
    # ABQ-DAL and DAL-ABQ stay distinct directional routes!
    assert "ABQ-DAL" in summary["routes"]
    assert "DAL-ABQ" in summary["routes"]
    assert summary["routes"]["ABQ-DAL"]["bidirectional"] is False
    assert summary["routes"]["ABQ-DAL"]["avg_air_time"] == 77.0
    assert summary["routes"]["DAL-ABQ"]["avg_air_time"] == 95.0
    # Validation targets & recommended config are populated
    assert summary["validation_targets"]["late_aircraft_mean_minutes"] > 0
    assert summary["recommended_config"]["delay_distribution"] == "lognormal"


def test_build_fleet_from_bts_and_simulate(tmp_path):
    sample_path = tmp_path / "wn_sample.tsv"
    sample_path.write_text(SAMPLE_TSV, encoding="utf-8")
    df = read_bts_file(sample_path)

    fleet, schedule = build_fleet_from_bts(
        df,
        airports=["ABQ", "DAL", "BWI"],
        num_reserve_aircraft=1,
    )
    assert "N7811F" in fleet
    assert "N297WN" in fleet
    assert len(fleet["N7811F"].assigned_flights) == 2
    assert len(schedule) == 3

    cfg = Config(simulation_days=1, recovery_strategy="none")
    m = run_simulation(schedule, fleet, cfg, simulation_seed=42)
    assert m.completed + m.cancelled == m.total_flights == 3
