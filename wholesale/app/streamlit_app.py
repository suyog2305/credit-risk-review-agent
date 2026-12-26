"""CreditLens demo: pick a case, run the review, answer the pauses, download the outputs.

Run from the project root:  streamlit run app/streamlit_app.py
Needs ANTHROPIC_API_KEY (or the key for the provider in .env). All decisions go through the graph;
this page only collects input and shows what the graph reports.
"""

import uuid

import streamlit as st

from creditlens.agents.llm import make_client
from creditlens.demo import (
    COLLATERAL_CHOICES,
    PROPERTY_CHOICES,
    RECOURSE_CHOICES,
    STAGE_CHOICES,
    can_finalize,
    fact_rows,
    gate_rows,
    grade_options,
    list_cases,
    pause_title,
    reason_code_options,
    run_paths,
    section5_rows,
)
from creditlens.graph import SYNTHETIC_DIR, ReviewRunner

st.set_page_config(page_title="CreditLens", layout="wide")


@st.cache_resource(show_spinner=False)
def get_runner() -> ReviewRunner:
    return ReviewRunner(make_client())


def start_new_review(case_id: str) -> None:
    st.session_state.thread = f"{case_id}-{uuid.uuid4().hex[:8]}"
    st.session_state.case_id = case_id
    st.session_state.summary = get_runner().start(case_id, SYNTHETIC_DIR / case_id, st.session_state.thread)


def resume(decision: dict) -> None:
    st.session_state.summary = get_runner().resume(st.session_state.thread, decision)


def show_escalation(payload: dict) -> None:
    st.subheader(pause_title(payload))
    st.write("The model could not settle these from the documents. Pick the answer that the file supports.")
    for item in payload["open_items"]:
        st.warning(f"**{item['item']}**: {item['decision']}")
    with st.form("escalate"):
        property_type = st.selectbox("Property type", ["(leave open)"] + PROPERTY_CHOICES)
        recourse = st.selectbox("Recourse", ["(leave open)"] + RECOURSE_CHOICES)
        collateral = st.selectbox("Collateral type", ["(leave open)"] + COLLATERAL_CHOICES)
        stage = st.selectbox("Credit stage", ["(leave open)"] + STAGE_CHOICES)
        acknowledge = st.checkbox("Acknowledge the model-raised questions")
        if st.form_submit_button("Continue review"):
            decision = {"acknowledge_model_questions": acknowledge}
            for key, value in [("property_type", property_type), ("recourse", recourse),
                               ("collateral_type", collateral), ("stage", stage)]:
                if value != "(leave open)":
                    decision[key] = value
            resume(decision)
            st.rerun()


def show_review(payload: dict) -> None:
    runner = get_runner()
    state = runner.snapshot(st.session_state.thread)
    st.subheader(pause_title(payload))

    cols = st.columns(4)
    cols[0].metric("Tier", payload["tier"])
    cols[1].metric("Bank grade", state.facts.bank_grade.value if state.facts.bank_grade.value else "Not stated")
    cols[2].metric("Proposed grade", payload["proposed_grade"] or "None")
    cols[3].metric("Rating action", payload["rating_action"])

    if payload["open_gates"]:
        st.error(f"{payload['open_gates']} gate(s) open. Approval cannot finalize the review until they clear.")
    else:
        st.success("All gates OK.")
    st.table(gate_rows(payload["gates"]) or [{"gate": "-", "name": "No open gates", "status": "OK", "message": ""}])

    tabs = st.tabs(["Narrative", "Facts and citations", "Tests and exceptions", "Ratios"])
    with tabs[0]:
        for section, text in payload["narrative"].items():
            st.markdown(f"**{section.replace('_', ' ').title()}**\n\n{text}")
        if payload["critic_notes"]:
            st.caption("Critic notes: " + "; ".join(payload["critic_notes"]))
    with tabs[1]:
        st.dataframe(fact_rows(state.facts), hide_index=True)
    with tabs[2]:
        st.dataframe(section5_rows(payload["tests"]), hide_index=True)
        st.dataframe(payload["exceptions"], hide_index=True)
    with tabs[3]:
        st.json(state.results.ratios.model_dump(mode="json"))

    st.divider()
    st.subheader("Reviewer decision")
    with st.form("review"):
        reviewer = st.text_input("Reviewer name")
        options = grade_options()
        current = payload["grade_in_use"] or payload["proposed_grade"]
        grade = st.selectbox(
            "Grade",
            options,
            index=options.index(current) if current in options else 0,
            help="Changing the grade recomputes the rating and redrafts the narrative before you can approve.",
        )
        reason = st.selectbox("Override reason code", reason_code_options(),
                              help="Required when the grade departs from the rubric baseline.")
        approve = st.checkbox("I approve this review")
        if st.form_submit_button("Submit decision"):
            if not reviewer.strip():
                st.error("Enter a reviewer name.")
            else:
                decision = {"reviewer": reviewer.strip(), "grade": grade, "approve": approve}
                if reason:
                    decision["reason_code"] = reason
                resume(decision)
                st.rerun()


def show_outcome(summary: dict) -> None:
    status = summary["status"]
    st.subheader(f"Review {status}")
    if status == "BLOCKED":
        state = get_runner().snapshot(st.session_state.thread)
        st.error("Pass 0 stopped this review before any rating. A rating-determinative document is missing or unreadable.")
        for entry in state.access_log:
            if entry["rating_determinative"] and (entry["status"] != "LOADED" or not entry["legible"]):
                st.write(f"- {entry['doc']}: {entry['reason'] or entry['status'].lower()}")
        return
    if status == "FINAL":
        st.success("Approved, all gates OK. Files are ready.")
    else:
        st.warning("Saved as DRAFT. Approval did not finalize it (an open gate or no approval).")
    paths = run_paths(st.session_state.case_id)
    cols = st.columns(3)
    for col, (name, path) in zip(cols, paths.items()):
        if path.exists():
            col.download_button(f"Download {name}", path.read_bytes(), file_name=name, key=name)


st.title("CreditLens: CRE credit risk review")
st.caption("Synthetic data and a fictional Example Bank policy. Not for real credit decisions.")

with st.sidebar:
    cases = list_cases(SYNTHETIC_DIR)
    if not cases:
        st.error("No synthetic cases found. Run scripts/make_synthetic_docs.py.")
        st.stop()
    case_id = st.selectbox("Case", cases)
    if st.button("Run review", type="primary"):
        try:
            get_runner()
        except RuntimeError as exc:
            st.error(str(exc))
            st.stop()
        start_new_review(case_id)
        st.rerun()

if "summary" not in st.session_state:
    st.info("Pick a case and press Run review.")
    st.stop()

summary = st.session_state.summary
if summary["paused"]:
    if summary["payload"]["kind"] == "escalate":
        show_escalation(summary["payload"])
    else:
        show_review(summary["payload"])
else:
    show_outcome(summary)
