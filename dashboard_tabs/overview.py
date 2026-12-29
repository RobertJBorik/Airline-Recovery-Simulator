import json
from pathlib import Path

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from analysis import paired_strategy_comparison


def render(results_df, root=None):
    st.title("Airline operations")
    st.caption(
        "A clear view of schedule reliability, disruption impact, OR-Tools optimization, "
        "statistical significance, and recovery performance."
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
            "hub storms, and disruption levels."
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
    average_recovery = (
        float(results_df["recovered_delay_minutes"].mean())
        if "recovered_delay_minutes" in results_df
        else 0.0
    )
    avg_cost = (
        float(results_df["total_operating_cost"].mean())
        if "total_operating_cost" in results_df
        else None
    )

    st.subheader("Scenario at a glance")
    metrics = st.columns(5 if avg_cost is not None else 4)
    metrics[0].metric("Simulations", f"{len(results_df):,}")
    metrics[1].metric("Flights completed", f"{completion_rate:.1f}%")
    metrics[2].metric("Avg delay / flight", f"{average_delay:.1f} min")
    metrics[3].metric("Avg delay avoided", f"{average_recovery:,.0f} min")
    if avg_cost is not None:
        metrics[4].metric("Avg operating cost", f"${avg_cost:,.0f}")

    # Optional aviation domain KPIs (passengers & FAR 117 crew duty)
    has_pax = "missed_connections" in results_df and results_df["missed_connections"].sum() > 0
    has_crew = "crew_duty_violations" in results_df and results_df["crew_duty_violations"].sum() > 0
    if has_pax or has_crew:
        dom_cols = st.columns(3)
        if has_pax:
            dom_cols[0].metric("Avg missed connections", f"{results_df['missed_connections'].mean():,.0f}")
            if "passenger_delay_minutes" in results_df:
                dom_cols[1].metric(
                    "Avg passenger delay (hrs)",
                    f"{results_df['passenger_delay_minutes'].mean() / 60:,.0f}",
                )
        if has_crew:
            dom_cols[2].metric("Avg crew duty call-ins", f"{results_df['crew_duty_violations'].mean():.1f}")

    # Paired statistical comparison
    stats_df = (
        paired_strategy_comparison(results_df, metric="total_delay_minutes", baseline="none")
        if {"recovery_strategy", "simulation_num"}.issubset(results_df.columns)
        else None
    )

    left, right = st.columns([1.25, 1])
    with left:
        st.subheader("Delay by recovery strategy (95% CI)")
        if stats_df is not None and not stats_df.empty:
            fig = go.Figure()
            fig.add_trace(
                go.Bar(
                    x=stats_df["recovery_strategy"],
                    y=stats_df["mean"],
                    error_y=dict(
                        type="data",
                        array=(stats_df["ci_95_high"] - stats_df["mean"]).tolist(),
                        visible=True,
                    ),
                    text=[f"{v:,.0f}" for v in stats_df["mean"]],
                    textposition="outside",
                )
            )
            fig.update_layout(
                yaxis_title="Mean total delay (min)",
                xaxis_title=None,
                showlegend=False,
            )
            st.plotly_chart(fig, use_container_width=True)
        elif "recovery_strategy" in results_df:
            strategy_delay = (
                results_df.groupby("recovery_strategy", as_index=False)["total_delay_minutes"]
                .mean()
                .sort_values("total_delay_minutes")
            )
            figure = px.bar(
                strategy_delay,
                x="recovery_strategy",
                y="total_delay_minutes",
                color="recovery_strategy",
            )
            figure.update_layout(showlegend=False, xaxis_title=None)
            st.plotly_chart(figure, use_container_width=True)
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
            st.plotly_chart(figure, use_container_width=True)

    if stats_df is not None and not stats_df.empty:
        st.subheader("Paired statistical significance vs. baseline")
        st.dataframe(stats_df, hide_index=True, use_container_width=True)

    # Display ML cascade delay risk predictor evaluation if available
    if root is not None:
        ml_path = Path(root) / "ml" / "delay_risk_metrics.json"
        if ml_path.is_file():
            with open(ml_path) as f:
                ml_report = json.load(f)
            with st.expander("ML cascade delay risk predictor metrics"):
                best = ml_report["best_model"]
                bm = ml_report["models"][best]
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Best model", best)
                c2.metric("ROC-AUC", f"{bm['roc_auc']:.4f}")
                c3.metric("PR-AUC", f"{bm['pr_auc']:.4f}")
                c4.metric("F1 Score", f"{bm['f1']:.4f}")
                st.caption(
                    f"Predicts `propagated_delay >= {ml_report['threshold_minutes']} min` "
                    f"on {ml_report['n_test']:,} held-out test flights "
                    f"(positive rate {ml_report['positive_rate']*100:.1f}%)."
                )

    if "simulation_num" in results_df:
        with st.expander("View simulation summary"):
            st.dataframe(results_df, hide_index=True, use_container_width=True)
