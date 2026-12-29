import pandas as pd
import streamlit as st

from copilot.tools import answer_query


SUGGESTED_PROMPTS = [
    "Which strategy wins overall on total delay?",
    "Which strategy is cheapest by total operating cost?",
    "What if a 3-day hub storm hits with cancellations?",
    "How accurate is the ML cascade delay predictor?",
]


def render(results_df, root):
    st.title("Ops What-If Copilot")
    st.caption(
        "Ask natural-language questions about your simulation. Every number is "
        "computed directly from the simulator, statistical tests, or ML evaluation artifacts."
    )

    st.write("**Quick questions:**")
    cols = st.columns(len(SUGGESTED_PROMPTS))
    clicked_prompt = None
    for idx, prompt in enumerate(SUGGESTED_PROMPTS):
        if cols[idx].button(prompt, key=f"copilot_quick_{idx}", use_container_width=True):
            clicked_prompt = prompt

    if "copilot_history" not in st.session_state:
        st.session_state["copilot_history"] = []

    user_prompt = st.chat_input("Ask e.g. 'What if a 3-day winter storm hits?'")
    active_query = clicked_prompt or user_prompt

    if active_query:
        with st.spinner("Running grounded analysis tool..."):
            result = answer_query(active_query, results_df, root)
        st.session_state["copilot_history"].append(
            {
                "query": active_query,
                "answer": result["answer"],
                "tool_used": result["tool_used"],
                "evidence": result["evidence"],
            }
        )

    for item in reversed(st.session_state["copilot_history"]):
        with st.chat_message("user"):
            st.write(item["query"])
        with st.chat_message("assistant"):
            st.caption(f"Tool invoked: `{item['tool_used']}`")
            st.markdown(item["answer"])
            ev = item["evidence"]
            if isinstance(ev, dict) and "comparison" in ev and ev["comparison"]:
                st.dataframe(pd.DataFrame(ev["comparison"]), hide_index=True, use_container_width=True)
            elif isinstance(ev, dict) and "table" in ev and ev["table"]:
                st.dataframe(pd.DataFrame(ev["table"]), hide_index=True, use_container_width=True)
