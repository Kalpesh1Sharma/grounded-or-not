"""Optional Streamlit interface. Run with python -m streamlit run app.py."""

import json
from pathlib import Path

import streamlit as st

from checker import check_grounding, check_required_facts, extract_claims
from review import _candidate, _differences


ROOT = Path(__file__).resolve().parent
DEMO = "Returns policy demo"
CUSTOM = "Custom text"
EXAMPLES = {
    case["name"]: case
    for case in json.loads((ROOT / "examples.json").read_text(encoding="utf-8"))
}

st.set_page_config(page_title="Grounded or Not", page_icon=":material/fact_check:", layout="wide")

# Static styling only. Submitted text always goes through plain text widgets.
st.html("""
<style>
.stMainBlockContainer {max-width: 1140px; padding: 3.6rem 2rem 4rem}
.stApp, header[data-testid="stHeader"] {background: #f5f7fb}
.st-key-inputs, .st-key-results, [data-testid="stMetric"] {
    background: white; border-radius: 16px; box-shadow: 0 2px 5px #172a4606;
}
.st-key-inputs, .st-key-results {padding: 1.4rem}
[data-testid="stText"] {font-family: inherit; white-space: pre-wrap; overflow-wrap: anywhere}
.stTextArea textarea {font-size: .92rem; line-height: 1.33}
.stTextArea label p, .stButton button p {font-weight: 600}
.st-key-inputs h3, .st-key-results h3 {font-size: 1.35rem; letter-spacing: -.025em}
.st-key-results hr {margin: .6rem 0}
[class*="st-key-statement"] [data-testid="stText"] {font-weight: 600; font-size: 1.06rem}
[data-testid="stMetricLabel"] p {color: #50637d; font-weight: 500}
[data-testid="stMetricValue"] {font-weight: 650; font-size: 1.85rem}
.st-key-supported [data-testid="stMetricValue"] {color: #087755}
.st-key-unsupported [data-testid="stMetricValue"] {color: #b33c42}
.st-key-missing [data-testid="stMetricValue"] {color: #945908}
.brand {display: flex; align-items: center; gap: 14px; margin-bottom: .65rem; position: relative}
.brand h1 {padding: 0 !important; margin: 0; font-size: 1.95rem; letter-spacing: -.035em; line-height: 1.2}
.brand p {color: #52637c; margin: 4px 0 0; font-size: .96rem}
.brand a {margin-left: auto; color: #2457b5; text-decoration: none; white-space: nowrap; font-weight: 600}
.brand a:hover {text-decoration: underline}
.mark {background: #245fdb; border-radius: 13px; width: 46px; height: 46px; flex: none;
       display: grid; place-items: center}
.mark::after {content: ""; width: 12px; height: 22px; border: solid white;
              border-width: 0 3px 3px 0; transform: translateY(-2px) rotate(45deg)}
@media (max-width: 700px) {
    .stMainBlockContainer {padding: 3.5rem 1rem 2rem}
    .st-key-inputs, .st-key-results {padding: 1rem}
    .brand h1 {font-size: 1.55rem}
    .brand p {font-size: .88rem}
    .brand a {position: absolute; top: 4px; right: 0; font-size: .88rem}
    .mark {display: none}
    .st-key-summary [data-testid="stColumn"] {min-width: 0; flex: 1 1 45%}
    .st-key-facts textarea {min-height: 108px}
}
</style>
<div class="brand">
  <span class="mark" aria-hidden="true"></span>
  <div><h1>Grounded or Not</h1><p>Check an AI answer against a policy, claim by claim.</p></div>
  <a href="https://github.com/Kalpesh1Sharma/grounded-or-not" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
</div>
""")


def load_example():
    state = st.session_state
    name = state.get("example", DEMO)
    state.facts = ""
    if name == DEMO:
        state.policy = (ROOT / "policy.txt").read_text(encoding="utf-8").strip()
        state.answer = (ROOT / "answer.txt").read_text(encoding="utf-8").strip()
        state.facts = "A receipt is required for all returns.\nRefunds are processed within 5 business days."
    elif name == CUSTOM:
        state.policy = state.answer = ""
    else:
        state.policy = EXAMPLES[name]["reference"]
        state.answer = EXAMPLES[name]["answer"]
    state.checked = name != CUSTOM


def mark_edited():
    st.session_state.checked = False


def show_claim(number, result, passages):
    supported = result["verdict"] == "SUPPORTED"
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(f"CLAIM {number:02}")
        st.badge("Supported" if supported else "Unsupported",
                 color="green" if supported else "red",
                 icon=":material/check_circle:" if supported else ":material/cancel:")
    with st.container(key=f"statement{number}"):
        st.text(result["claim"])
    st.text(result["reason"])
    if supported:
        with st.expander("Supporting evidence"):
            st.text(result["evidence"])
    else:
        candidate = _candidate(result["claim"], passages)
        if candidate:
            with st.expander("Candidate passage · review only", expanded=True):
                st.text(candidate)
                for difference in _differences(candidate, result["claim"]):
                    st.text(difference)
        else:
            st.caption("No relevant reference found.")


def show_facts(results):
    if not results:
        st.caption("Add one required fact per line above to check for omissions.")
    for number, result in enumerate(results, 1):
        if number > 1:
            st.divider()
        status = result["status"]
        colors = {"PRESENT": "green", "NOT_FOUND": "orange", "UNVERIFIED_REQUIREMENT": "gray"}
        st.badge(status.replace("_", " ").capitalize(), color=colors[status])
        st.text(result["fact"])
        st.text(result["reason"])
        if result["reference_evidence"]:
            with st.expander("Matching passages"):
                st.caption("Reference policy")
                st.text(result["reference_evidence"])
                if result["answer_evidence"]:
                    st.caption("AI answer")
                    st.text(result["answer_evidence"])


def show_results(policy, answer, facts):
    claims = check_grounding(policy, answer)
    completeness = check_required_facts(policy, answer, facts) if facts else []
    passages = extract_claims(policy)
    supported = sum(item["verdict"] == "SUPPORTED" for item in claims)
    missing = sum(item["status"] == "NOT_FOUND" for item in completeness)

    metrics = [
        ("total", "Total claims", len(claims)), ("supported", "Supported", supported),
        ("unsupported", "Unsupported", len(claims) - supported),
        ("missing", "Missing required facts", missing),
    ]
    with st.container(key="summary"):
        for column, (key, label, count) in zip(st.columns(4), metrics):
            with column.container(key=key):
                st.metric(label, count, border=True)

    with st.container(border=True, key="results"):
        title, download = st.columns([3, 1], vertical_alignment="center")
        title.subheader("Evaluation results", anchor=False)
        payload = {"grounding": claims, "completeness": completeness} if facts else claims
        download.download_button("Download JSON", json.dumps(payload, indent=2),
                                 "grounding.json", "application/json", icon=":material/download:",
                                 on_click="ignore", width="stretch")
        review, coverage = st.tabs([f"Claims ({len(claims)})", f"Required facts ({len(completeness)})"])
        with review:
            for number, result in enumerate(claims, 1):
                if number > 1:
                    st.divider()
                show_claim(number, result, passages)
        with coverage:
            show_facts(completeness)


if "policy" not in st.session_state:
    load_example()

with st.container(border=True, key="inputs"):
    heading, picker, reset = st.columns([5, 3, 1.3], vertical_alignment="center")
    heading.subheader("Evaluation inputs", anchor=False)
    picker.selectbox("Choose an example", [DEMO, *EXAMPLES, CUSTOM], key="example",
                     on_change=load_example, label_visibility="collapsed")
    reset.button("Reset", icon=":material/restart_alt:", on_click=load_example, width="stretch")
    left, right = st.columns(2, gap="medium")
    policy = left.text_area("Reference policy", key="policy", height=276,
                            placeholder="Paste your policy or source document", on_change=mark_edited)
    answer = right.text_area("AI answer", key="answer", height=276,
                             placeholder="Paste the response to check", on_change=mark_edited)
    requirements, action = st.columns([3, 1], vertical_alignment="bottom")
    raw = requirements.text_area("Required facts  ·  Optional, one per line", key="facts", height=88,
                                 placeholder="Enter a fact the answer should include", on_change=mark_edited)
    if action.button("Check Grounding", type="primary", width="stretch", icon=":material/fact_check:"):
        st.session_state.checked = True

if st.session_state.checked:
    if not policy.strip() or not answer.strip():
        st.warning("Enter both the reference policy and the AI answer to check grounding.")
    else:
        show_results(policy, answer, [line.strip() for line in raw.splitlines() if line.strip()])

st.caption("The checker matches complete statements after normalization and a few explicit phrase "
           "equivalences. Unsupported means insufficient evidence. Similar passages are shown for "
           "review only. Inputs stay in this session.")
