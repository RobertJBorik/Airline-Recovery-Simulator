import streamlit as st


def _filtered_flights(flights_df):
    filtered = flights_df.copy()
    controls = st.columns(4)

    if "recovery_strategy" in filtered:
        strategies = ["All"] + sorted(
            filtered["recovery_strategy"].dropna().astype(str).unique()
        )
        strategy = controls[0].selectbox("Recovery strategy", strategies)
        if strategy != "All":
            filtered = filtered[filtered["recovery_strategy"] == strategy]

    if "simulation_num" in filtered:
        simulations = sorted(filtered["simulation_num"].dropna().unique())
        if simulations:
            simulation = controls[1].selectbox(
                "Simulation run",
                ["All"] + simulations,
                format_func=lambda value: (
                    "All runs" if value == "All" else f"Run {int(value)}"
                ),
            )
            if simulation != "All":
                filtered = filtered[filtered["simulation_num"] == simulation]

    if "origin" in filtered:
        origins = ["All"] + sorted(filtered["origin"].dropna().unique())
        origin = controls[2].selectbox("Origin", origins)
        if origin != "All":
            filtered = filtered[filtered["origin"] == origin]

    if "status" in filtered:
        statuses = ["All"] + sorted(filtered["status"].dropna().unique())
        status = controls[3].selectbox("Status", statuses)
        if status != "All":
            filtered = filtered[filtered["status"] == status]

    return filtered


def render(summary_df, flights_df):
    st.title("Data & downloads")
    st.caption("Filter flight-level results, inspect records, and export your dataset.")

    if flights_df.empty:
        st.info(
            "No flight records are available yet. Create a simulation to generate "
            "a downloadable dataset."
        )
        return

    filtered = _filtered_flights(flights_df)
    metric_columns = st.columns(3)
    metric_columns[0].metric("Matching records", f"{len(filtered):,}")
    metric_columns[1].metric(
        "Completed",
        f"{int(filtered['status'].eq('Completed').sum()):,}"
        if "status" in filtered
        else "—",
    )
    metric_columns[2].metric(
        "Average flight delay",
        f"{filtered['delay_minutes'].mean():.1f} min"
        if "delay_minutes" in filtered and not filtered.empty
        else "—",
    )

    st.dataframe(
        filtered.head(1000),
        hide_index=True,
        width='stretch',
        height=520,
    )
    if len(filtered) > 1000:
        st.caption("Showing the first 1,000 matching rows; the downloads include all matching rows.")

    st.subheader("Export data")
    downloads = st.columns(3)
    downloads[0].download_button(
        "Download filtered flights",
        data=filtered.to_csv(index=False).encode("utf-8"),
        file_name="flight_results_filtered.csv",
        mime="text/csv",
        width='stretch',
    )
    downloads[1].download_button(
        "Download all flight records",
        data=flights_df.to_csv(index=False).encode("utf-8"),
        file_name="flight_results.csv",
        mime="text/csv",
        width='stretch',
    )
    if not summary_df.empty:
        downloads[2].download_button(
            "Download simulation summary",
            data=summary_df.to_csv(index=False).encode("utf-8"),
            file_name="simulation_results.csv",
            mime="text/csv",
            width='stretch',
        )
    else:
        downloads[2].button(
            "Download simulation summary",
            disabled=True,
            width='stretch',
        )
