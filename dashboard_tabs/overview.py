import plotly.express as px
import streamlit as st


def render(results_df):
    st.title("Airline operations")
    st.caption(
        "A clear view of schedule reliability, disruption impact, and recovery "
        "performance."
    )

    if results_df.empty:
        st.info(
            "Your workspace is ready. Create a simulation to generate scenario "
            "results, then return here to explore the outcomes."
        )
        st.subheader("What you can explore")
        first, second, third = st.columns(3)
        first.markdown(
            "**Build a scenario**\n\nChoose the schedule length, recovery policy, "
            "and disruption levels."
        )
        second.markdown(
            "**Watch the network**\n\nReplay aircraft moving between airports "
            "over the simulation."
        )
        third.markdown(
            "**Take your data**\n\nInspect flight-level records and download CSVs "
            "for further analysis."
        )
        return

    required = {"total_delay_minutes", "completed"}
    if not required.issubset(results_df.columns):
        st.error("The available summary data is missing required simulation metrics.")
        return

    total_flights = (
        int(results_df["total_flights"].sum()) if "total_flights" in results_df else 0
    )
    average_delay = (
        float(results_df["total_delay_minutes"].sum() / total_flights)
        if total_flights
        else 0.0
    )
    completion_rate = (
        float(results_df["completed"].sum() / total_flights * 100)
        if total_flights
        else 0.0
    )
    average_total_delay = float(results_df["total_delay_minutes"].mean())
    average_recovery = (
        float(results_df["recovered_delay_minutes"].mean())
        if "recovered_delay_minutes" in results_df
        else 0.0
    )

    st.subheader("Scenario at a glance")
    metrics = st.columns(4)
    metrics[0].metric("Simulations", f"{len(results_df):,}")
    metrics[1].metric("Flights completed", f"{completion_rate:.1f}%")
    metrics[2].metric("Average delay per flight", f"{average_delay:.1f} min")
    metrics[3].metric("Average delay avoided", f"{average_recovery:,.0f} min")

    left, right = st.columns([1.25, 1])
    with left:
        st.subheader("Delay by recovery strategy")
        if "recovery_strategy" in results_df:
            strategy_delay = (
                results_df.groupby("recovery_strategy", as_index=False)[
                    "total_delay_minutes"
                ]
                .mean()
                .sort_values("total_delay_minutes")
            )
            figure = px.bar(
                strategy_delay,
                x="recovery_strategy",
                y="total_delay_minutes",
                color="recovery_strategy",
                labels={
                    "recovery_strategy": "Recovery strategy",
                    "total_delay_minutes": "Average total delay (min)",
                },
            )
            figure.update_layout(showlegend=False, xaxis_title=None)
            st.plotly_chart(figure, width='stretch')
        else:
            st.info("Strategy comparison is unavailable in this dataset.")

    with right:
        st.subheader("Delay distribution")
        if "recovery_strategy" in results_df:
            figure = px.box(
                results_df,
                x="recovery_strategy",
                y="total_delay_minutes",
                color="recovery_strategy",
                labels={
                    "recovery_strategy": "Recovery strategy",
                    "total_delay_minutes": "Total delay (min)",
                },
            )
            figure.update_layout(showlegend=False, xaxis_title=None)
            st.plotly_chart(figure, width='stretch')
        else:
            st.metric("Average total delay", f"{average_total_delay:,.0f} min")

    if "simulation_num" in results_df:
        with st.expander("View simulation summary"):
            st.dataframe(results_df, hide_index=True, width='stretch')
