# Company Analyzer website (Streamlit)
# Run locally:   streamlit run app.py
# Secrets needed (Streamlit Cloud -> App settings -> Secrets):
#   ANTHROPIC_API_KEY = "sk-ant-..."
#   SEC_EMAIL = "you@example.com"

import re
from datetime import date, datetime

import streamlit as st
import analyzer

DAILY_LIMIT = 20   # max NEW reports per day across all visitors (protects your API credit)

st.set_page_config(page_title="Company Analyzer", page_icon="📊", layout="wide")
analyzer.configure(st.secrets["SEC_EMAIL"], st.secrets["ANTHROPIC_API_KEY"])


@st.cache_resource
def shared_state():
    """Shared by every visitor while the app is running."""
    return {"day": date.today(), "count": 0, "reports": {}, "log": []}


def reset_if_new_day(state):
    if state["day"] != date.today():
        state.update(day=date.today(), count=0, reports={})


state = shared_state()
reset_if_new_day(state)

# ---------------- Page ----------------

st.title("📊 Company Analyzer")
st.write("Type a stock ticker to get an AI-written investment snapshot built from "
         "official SEC filings: annual and quarterly reports, the latest earnings "
         "release, valuation and insider trading.")

with st.form("search"):
    col1, col2 = st.columns([3, 1])
    ticker = col1.text_input("Ticker", placeholder="e.g. NKE, GS, MSFT",
                             label_visibility="collapsed")
    go = col2.form_submit_button("Analyze", use_container_width=True)

with st.sidebar:
    st.subheader("About")
    st.write("Numbers in the financials table come straight from the SEC's XBRL "
             "data, not from the AI. Built by a high school student as a research project.")
    st.caption("For educational purposes only. Not investment advice.")
    st.divider()
    st.metric("Reports generated today", state["count"])
    st.metric("Total lookups since last restart", len(state["log"]))

# ---------------- Run ----------------

if go:
    ticker = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z.\-]{0,5}", ticker):
        st.error("Please enter a valid ticker, like NKE or BRK.B.")
        st.stop()

    state["log"].append((datetime.now().isoformat(timespec="seconds"), ticker))
    result = state["reports"].get(ticker)   # same ticker today = reuse, costs nothing

    if result is None:
        if state["count"] >= DAILY_LIMIT:
            st.warning("The daily report limit has been reached. Please try again tomorrow.")
            st.stop()
        with st.status(f"Analyzing {ticker}... this takes 1-2 minutes", expanded=True) as status:
            try:
                result = analyzer.analyze(ticker, log=st.write)
            except Exception as e:
                status.update(label="Something went wrong", state="error")
                st.error(f"Couldn't analyze {ticker}: {e}")
                st.stop()
            state["reports"][ticker] = result
            state["count"] += 1
            status.update(label="Done!", state="complete", expanded=False)

    st.header(f"{result['company']} ({result['ticker']})")
    tabs = st.tabs(["Report", "Financials", "Valuation", "Insider trading", "Sources"])
    with tabs[0]:
        st.markdown(result["report"])
        st.download_button("Download report", result["report"],
                           file_name=f"{result['ticker']}_snapshot.md")
    with tabs[1]:
        st.caption("Official SEC XBRL data, last two fiscal years")
        st.code(result["financials"], language=None)
    with tabs[2]:
        st.code(result["market"], language=None)
    with tabs[3]:
        st.caption("Open-market buys and sales from SEC Form 4 filings")
        st.code(result["insiders"], language=None)
    with tabs[4]:
        for name, filed, url in result["filings"]:
            st.markdown(f"- **{name}**, filed {filed}: [view on SEC.gov]({url})")
