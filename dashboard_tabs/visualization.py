import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from loaders import load_airports


def _time_label(minutes):
    day = int(minutes // 1440) + 1
    day_minutes = int(minutes % 1440)
    return f"Day {day}, {day_minutes // 60:02d}:{day_minutes % 60:02d}"


def _position_for_aircraft(flights, time, airports):
    active_flight = None
    for flight in flights:
        if flight["actual_departure"] <= time < flight["actual_arrival"]:
            active_flight = flight
            break

    if active_flight is not None:
        origin = airports.get(active_flight["origin"])
        destination = airports.get(active_flight["destination"])
        if origin is None or destination is None:
            return None
        duration = max(
            1,
            active_flight["actual_arrival"] - active_flight["actual_departure"],
        )
        progress = (time - active_flight["actual_departure"]) / duration
        latitude = origin.latitude + (destination.latitude - origin.latitude) * progress
        longitude = origin.longitude + (destination.longitude - origin.longitude) * progress
        label = f"In flight to {active_flight['destination']}"
        return latitude, longitude, label

    arrived = [
        flight
        for flight in flights
        if flight["actual_arrival"] <= time
    ]
    airport_code = (
        arrived[-1]["destination"] if arrived else flights[0]["origin"]
    )
    airport = airports.get(airport_code)
    if airport is None:
        return None
    return airport.latitude, airport.longitude, f"At {airport_code}"


def _make_figure(flights_df, airport_lookup, interval):
    records = flights_df.dropna(subset=["aircraft"]).copy()
    records = records[records["status"] != "Cancelled"]
    if records.empty:
        return None

    for column in ("actual_departure", "actual_arrival"):
        records[column] = pd.to_numeric(records[column], errors="coerce")
    records = records.dropna(subset=["actual_departure", "actual_arrival"])
    if records.empty:
        return None

    grouped = {
        str(aircraft): group.sort_values("actual_departure").to_dict("records")
        for aircraft, group in records.groupby("aircraft")
    }
    start = int(records["actual_departure"].min())
    end = int(records["actual_arrival"].max())
    frame_count = max(1, math.ceil((end - start) / interval) + 1)
    times = [start + index * interval for index in range(frame_count)]
    if times[-1] < end:
        times.append(end)

    route_pairs = sorted(
        {
            tuple(sorted((str(row.origin), str(row.destination))))
            for row in records.itertuples()
            if row.origin in airport_lookup and row.destination in airport_lookup
        }
    )
    route_lats = []
    route_lons = []
    for origin_code, destination_code in route_pairs:
        origin = airport_lookup[origin_code]
        destination = airport_lookup[destination_code]
        route_lats.extend([origin.latitude, destination.latitude, None])
        route_lons.extend([origin.longitude, destination.longitude, None])

    airport_codes = sorted(
        {
            code
            for row in records.itertuples()
            for code in (str(row.origin), str(row.destination))
            if code in airport_lookup
        }
    )
    figure = go.Figure()
    figure.add_trace(
        go.Scattergeo(
            lat=route_lats,
            lon=route_lons,
            mode="lines",
            line={"width": 1, "color": "rgba(80, 110, 150, 0.20)"},
            hoverinfo="skip",
            name="Routes",
        )
    )
    figure.add_trace(
        go.Scattergeo(
            lat=[airport_lookup[code].latitude for code in airport_codes],
            lon=[airport_lookup[code].longitude for code in airport_codes],
            mode="markers+text",
            text=airport_codes,
            textposition="bottom center",
            marker={"size": 6, "color": "#7f8ea3"},
            textfont={"size": 9, "color": "#526174"},
            hovertemplate="<b>%{text}</b><extra>Airport</extra>",
            name="Airports",
        )
    )

    frames = []
    for time in times:
        latitudes = []
        longitudes = []
        aircraft_labels = []
        position_labels = []
        for tail_number, aircraft_flights in grouped.items():
            position = _position_for_aircraft(
                aircraft_flights,
                time,
                airport_lookup,
            )
            if position is None:
                continue
            latitude, longitude, label = position
            latitudes.append(latitude)
            longitudes.append(longitude)
            aircraft_labels.append(tail_number)
            position_labels.append(label)

        plane_trace = go.Scattergeo(
            lat=latitudes,
            lon=longitudes,
            mode="markers+text",
            text=aircraft_labels,
            textposition="top center",
            marker={
                "size": 10,
                "color": "#1976d2",
                "line": {"width": 1, "color": "white"},
            },
            textfont={"size": 9, "color": "#12569a"},
            customdata=position_labels,
            hovertemplate="<b>%{text}</b><br>%{customdata}<extra>Aircraft</extra>",
            name="Aircraft",
        )
        frames.append(
            go.Frame(
                name=str(time),
                data=[plane_trace],
                traces=[2],
                layout={"title": f"Aircraft network · {_time_label(time)}"},
            )
        )

    figure.add_trace(frames[0].data[0])
    figure.frames = frames
    slider_steps = [
        {
            "args": [
                [str(time)],
                {
                    "frame": {"duration": 0, "redraw": True},
                    "mode": "immediate",
                    "transition": {"duration": 0},
                },
            ],
            "label": _time_label(time),
            "method": "animate",
        }
        for time in times
    ]
    figure.update_layout(
        title=f"Aircraft network · {_time_label(times[0])}",
        height=680,
        margin={"l": 10, "r": 10, "t": 70, "b": 45},
        legend={"orientation": "h", "y": 1.02, "x": 0},
        geo={
            "scope": "north america",
            "projection": {"type": "natural earth"},
            "showland": True,
            "landcolor": "#f2f5f8",
            "showocean": True,
            "oceancolor": "#e9f2f8",
            "showlakes": True,
            "lakecolor": "#e9f2f8",
            "showcountries": True,
            "countrycolor": "#d4dce5",
            "showcoastlines": True,
            "coastlinecolor": "#d4dce5",
            "fitbounds": "locations",
        },
        updatemenus=[
            {
                "type": "buttons",
                "direction": "left",
                "x": 0,
                "y": -0.10,
                "showactive": False,
                "buttons": [
                    {
                        "label": "▶ Play",
                        "method": "animate",
                        "args": [
                            None,
                            {
                                "frame": {"duration": 350, "redraw": True},
                                "fromcurrent": True,
                                "transition": {"duration": 0},
                            },
                        ],
                    },
                    {
                        "label": "❚❚ Pause",
                        "method": "animate",
                        "args": [
                            [None],
                            {
                                "frame": {"duration": 0, "redraw": False},
                                "mode": "immediate",
                                "transition": {"duration": 0},
                            },
                        ],
                    },
                ],
            }
        ],
        sliders=[
            {
                "active": 0,
                "currentvalue": {"prefix": "Time: "},
                "pad": {"t": 30},
                "steps": slider_steps,
            }
        ],
    )
    return figure


def render(flights_df, root):
    st.title("Network replay")
    st.caption(
        "Follow aircraft across the route network. Use Play or the timeline to "
        "move through the selected simulation."
    )

    if flights_df.empty:
        st.info("Create a simulation first to see aircraft moving across the network.")
        return

    selectors = st.columns(3)
    filtered = flights_df
    if "recovery_strategy" in filtered:
        strategies = sorted(filtered["recovery_strategy"].dropna().unique())
        strategy = selectors[0].selectbox("Recovery strategy", strategies)
        filtered = filtered[filtered["recovery_strategy"] == strategy]
    if "simulation_num" in filtered:
        simulations = sorted(filtered["simulation_num"].dropna().unique())
        simulation = selectors[1].selectbox(
            "Simulation run",
            simulations,
            format_func=lambda value: f"Run {int(value)}",
        )
        filtered = filtered[filtered["simulation_num"] == simulation]

    interval_label = selectors[2].selectbox(
        "Timeline interval",
        ["30 minutes", "1 hour", "2 hours", "3 hours"],
        index=1,
    )
    interval = {
        "30 minutes": 30,
        "1 hour": 60,
        "2 hours": 120,
        "3 hours": 180,
    }[interval_label]

    try:
        airport_lookup = load_airports(str(root / "data" / "airports.json"))
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Could not load airport locations for the map: {error}")
        return

    figure = _make_figure(filtered, airport_lookup, interval)
    if figure is None:
        st.warning("No flight movements are available for this simulation.")
        return

    completed = (
        int(filtered["status"].eq("Completed").sum())
        if "status" in filtered
        else 0
    )
    delayed = (
        int(filtered["delay_minutes"].gt(0).sum())
        if "delay_minutes" in filtered
        else 0
    )
    recovered = (
        int(filtered["recovery_applied"].fillna(False).astype(bool).sum())
        if "recovery_applied" in filtered
        else 0
    )
    metrics = st.columns(3)
    metrics[0].metric("Flights completed", f"{completed:,}")
    metrics[1].metric("Flights with delay", f"{delayed:,}")
    metrics[2].metric("Flights with recovery", f"{recovered:,}")
    st.plotly_chart(figure, width='stretch')
    st.caption(
        "Aircraft positions are interpolated between airport coordinates for "
        "visualization; they are illustrative, not live tracking data."
    )
