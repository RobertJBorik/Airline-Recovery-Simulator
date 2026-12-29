from pathlib import Path

import pandas as pd
import streamlit as st

from dashboard_tabs import copilot, create_simulation, dataset, overview, visualization


ROOT = Path(__file__).resolve().parent
RESULTS_PATH = ROOT / "results" / "simulation_results.csv"
FLIGHTS_PATH = ROOT / "results" / "flight_results.csv"

st.set_page_config(
    page_title="Airline Recovery Simulator",
    page_icon="✈️",
    layout="wide",
)


@st.cache_data(show_spinner=False)
def load_summary(path, modified_time):
    del modified_time
    return pd.read_csv(path)


@st.cache_data(show_spinner="Loading flight records...")
def load_flights(path, modified_time):
    del modified_time
    return pd.read_csv(path)


def current_summary():
    if "simulation_results" in st.session_state:
        return st.session_state["simulation_results"]
    if RESULTS_PATH.is_file() and RESULTS_PATH.stat().st_size:
        return load_summary(str(RESULTS_PATH), RESULTS_PATH.stat().st_mtime)
    return pd.DataFrame()


def current_flights():
    if "flight_results" in st.session_state:
        return st.session_state["flight_results"]
    if FLIGHTS_PATH.is_file() and FLIGHTS_PATH.stat().st_size:
        return load_flights(str(FLIGHTS_PATH), FLIGHTS_PATH.stat().st_mtime)
    return pd.DataFrame()


st.sidebar.title("✈️ Airline Recovery")
page = st.sidebar.radio(
    "Workspace",
    [
        "Overview",
        "Create simulation",
        "Ops Copilot",
        "Network replay",
        "Data & downloads",
    ],
    label_visibility="collapsed",
)
st.sidebar.caption("Explore disruption scenarios, OR-Tools optimization, ML risk, and recovery outcomes.")

if page == "Overview":
    overview.render(current_summary(), ROOT)
elif page == "Create simulation":
    create_simulation.render(ROOT)
elif page == "Ops Copilot":
    copilot.render(current_summary(), ROOT)
elif page == "Network replay":
    visualization.render(current_flights(), ROOT)
else:
    dataset.render(current_summary(), current_flights())
