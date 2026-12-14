# Company Analyzer website (Streamlit) — "equity research terminal" design
# Run locally:   streamlit run app.py
# Secrets needed (Streamlit Cloud -> App settings -> Secrets):
#   ANTHROPIC_API_KEY = "sk-ant-..."
#   SEC_EMAIL = "you@example.com"

import re
from datetime import date, datetime
from html import escape

import streamlit as st
import analyzer

DAILY_LIMIT = 20   # max NEW reports per day across all visitors (protects your API credit)
EXAMPLES = ["NKE", "MU", "ORCL", "GS", "MSFT"]

st.set_page_config(page_title="Company Analyzer | Equity Research Terminal",
                   page_icon="📈", layout="wide")
analyzer.configure(st.secrets["SEC_EMAIL"], st.secrets["ANTHROPIC_API_KEY"])

# ---------------------------------------------------------------- styling
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=Inter:wght@400;600;800&display=swap');
:root { --amber:#F5A623; --green:#21C07A; --red:#FF5A5F; --line:#1E2A38; --panel:#0F1620; --muted:#8A9BB0; }
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
.block-container { padding-top: 3.2rem; max-width: 1200px; }
#MainMenu, footer { visibility: hidden; }

.topbar { display:flex; justify-content:space-between; align-items:center;
  border-bottom:2px solid var(--amber); padding:6px 0 10px; margin-bottom:18px;
  font-family:'IBM Plex Mono', monospace; font-size:13px; color:var(--muted); letter-spacing:.06em; }
.brand { color:var(--amber); font-weight:600; font-size:15px; }
.live { color:var(--green); }

.hero h1 { font-size:42px; font-weight:800; margin:0 0 4px; letter-spacing:-.02em; }
.hero p { color:var(--muted); font-size:16px; margin:0 0 18px; }

.co-head { display:flex; align-items:baseline; gap:14px; flex-wrap:wrap; margin:10px 0 14px; }
.co-name { font-size:30px; font-weight:800; }
.tick { font-family:'IBM Plex Mono', monospace; background:var(--amber); color:#000;
  padding:2px 8px; border-radius:3px; font-weight:600; font-size:14px; }
.px { font-family:'IBM Plex Mono', monospace; font-size:26px; font-weight:600; }
.up { color:var(--green); } .down { color:var(--red); }

.tiles { display:grid; grid-template-columns:repeat(auto-fit, minmax(125px, 1fr)); gap:10px; margin-bottom:18px; }
.tile { background:var(--panel); border:1px solid var(--line); border-top:2px solid var(--amber);
  padding:10px 12px; border-radius:4px; }
.tile .k { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.08em; }
.tile .v { font-family:'IBM Plex Mono', monospace; font-size:18px; font-weight:600; margin-top:2px; white-space:nowrap; }
.tile .s { font-family:'IBM Plex Mono', monospace; font-size:12px; margin-top:2px; }

table.fin, table.fin th, table.fin td { border-left:none !important; border-right:none !important; border-top:none; }
table.fin { width:100%; border-collapse:collapse; font-family:'IBM Plex Mono', monospace; font-size:14px; }
table.fin th { text-align:right; color:var(--muted); font-weight:400; font-size:11px; text-transform:uppercase;
  letter-spacing:.08em; border-bottom:1px solid var(--amber); padding:8px; }
table.fin th:first-child, table.fin td:first-child { text-align:left; }
table.fin td { text-align:right; padding:8px; border-bottom:1px solid var(--line); }
table.fin tr:hover td { background:#131D29; }

[data-testid="stMarkdownContainer"] h2, [data-testid="stMarkdownContainer"] h3 { color:var(--amber); font-size:22px; border-bottom:1px solid var(--line); padding-bottom:4px; margin-top:22px; }
.note { color:var(--muted); font-size:12px; }
div[data-testid="stForm"] { border:1px solid var(--line); background:var(--panel); }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------- shared state
@st.cache_resource
def shared_state():
    """Shared by every visitor while the app is running."""
    return {"day": date.today(), "count": 0, "reports": {}, "log": []}


state = shared_state()
if state["day"] != date.today():
    state.update(day=date.today(), count=0, reports={})


# ---------------------------------------------------------------- helpers
def money(v):
    if v is None:
        return "—"
    return f"${v / 1e12:,.2f}T" if abs(v) >= 1e12 else f"${v / 1e9:,.1f}B" if abs(v) >= 1e9 else f"${v / 1e6:,.0f}M"


def pct_html(p):
    if p is None:
        return "—"
    cls = "up" if p >= 0 else "down"
    arrow = "▲" if p >= 0 else "▼"
    return f'<span class="{cls}">{arrow} {abs(p):.1f}%</span>'


def tiles(items):
    """items: (label, value) or (label, value, small line underneath)"""
    cells = "".join(f'<div class="tile"><div class="k">{escape(i[0])}</div><div class="v">{i[1]}</div>'
                    + (f'<div class="s">{i[2]}</div>' if len(i) > 2 and i[2] else "") + '</div>'
                    for i in items)
    st.markdown(f'<div class="tiles">{cells}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- header
st.markdown(f"""
<div class="topbar">
  <span class="brand">◆ COMPANY ANALYZER</span>
  <span>EQUITY RESEARCH TERMINAL · {date.today():%b %d, %Y}</span>
  <span class="live">● SEC EDGAR LIVE</span>
</div>
<div class="hero">
  <h1>AI equity research, built on SEC filings.</h1>
  <p>Enter a ticker for an investment snapshot: annual and quarterly results, the latest
  earnings release, valuation and insider trading, with every financial figure verified
  against official SEC data.</p>
</div>
""", unsafe_allow_html=True)

with st.form("search"):
    c1, c2 = st.columns([4, 1])
    typed = c1.text_input("Ticker", placeholder="Enter a ticker, e.g. NKE",
                          label_visibility="collapsed")
    submitted = c2.form_submit_button("ANALYZE ▸", use_container_width=True, type="primary")

ex_cols = st.columns(len(EXAMPLES) + 3)
ex_cols[0].markdown('<span class="note">TRY:</span>', unsafe_allow_html=True)
clicked = None
for col, t in zip(ex_cols[1:], EXAMPLES):
    if col.button(t, key=f"ex_{t}", use_container_width=True):
        clicked = t

with st.sidebar:
    st.markdown("### About")
    st.write("Every number in the financials table comes straight from the SEC's XBRL "
             "data, not from the AI. The AI is told to use only verified figures and to "
             "say \"not found\" instead of guessing.")
    st.caption("Built by a high school student as an equity research project. "
               "For educational purposes only. Not investment advice.")
    st.divider()
    st.metric("Reports generated today", state["count"])
    st.metric("Lookups since last restart", len(state["log"]))

# ---------------------------------------------------------------- run
request = clicked or (typed.strip().upper() if submitted else None)
if request:
    if not re.fullmatch(r"[A-Z][A-Z.\-]{0,5}", request):
        st.error("Please enter a valid ticker, like NKE or BRK.B.")
        st.stop()
    st.session_state["ticker"] = request
    state["log"].append((datetime.now().isoformat(timespec="seconds"), request))

ticker = st.session_state.get("ticker")
if not ticker:
    st.stop()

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
            st.session_state.pop("ticker", None)
            st.stop()
        state["reports"][ticker] = result
        state["count"] += 1
        status.update(label="Analysis complete", state="complete", expanded=False)

# ---------------------------------------------------------------- results
m = result.get("market_data", {})
price_html = ""
if m.get("price"):
    price_html = f'<span class="px">${m["price"]:,.2f}</span> {pct_html(m.get("return_1y"))} <span class="note">1Y</span>'
st.markdown(f"""
<div class="co-head">
  <span class="co-name">{escape(result['company'])}</span>
  <span class="tick">{escape(result['ticker'])}</span>
  {price_html}
</div>""", unsafe_allow_html=True)

latest = {r["metric"]: r for r in result.get("fin_rows", [])}
rev, ni = latest.get("Revenue", {}), latest.get("Net income", {})
tiles([
    ("Market cap", money(m.get("market_cap"))),
    ("P/E (last FY)", f'{m["pe"]:.1f}x' if m.get("pe") else "—"),
    ("Price / sales", f'{m["ps"]:.1f}x' if m.get("ps") else "—"),
    ("52-week range", f'${m["low"]:,.0f}–{m["high"]:,.0f}' if m.get("low") else "—"),
    ("Revenue (FY)", rev.get("latest") or "—",
     pct_html(rev["change"]) + " YoY" if rev.get("change") is not None else ""),
    ("Net income (FY)", ni.get("latest") or "—",
     pct_html(ni["change"]) + " YoY" if ni.get("change") is not None else ""),
])

tab_report, tab_fin, tab_ins, tab_src = st.tabs(["RESEARCH NOTE", "FINANCIALS", "INSIDER ACTIVITY", "SOURCES"])

with tab_report:
    with st.container(border=True):
        st.markdown(result["report"])
    st.download_button("⬇ Download research note", result["report"],
                       file_name=f"{result['ticker']}_research_note.md")

with tab_fin:
    rows = "".join(
        f"<tr><td>{escape(r['metric'])}</td>"
        f"<td>{r.get('prior') or '—'}</td><td>{r.get('latest') or '—'}</td>"
        f"<td>{pct_html(r.get('change'))}</td></tr>"
        for r in result.get("fin_rows", []))
    first = next((r for r in result.get("fin_rows", []) if r.get("latest_end")), {})
    st.markdown(f"""
    <table class="fin">
      <tr><th>Metric</th><th>Prior FY ({first.get('prior_end', '')})</th>
          <th>Latest FY ({first.get('latest_end', '')})</th><th>YoY</th></tr>
      {rows}
    </table>
    <p class="note">Source: SEC XBRL company facts (official filed data). Not AI-generated.</p>
    """, unsafe_allow_html=True)

with tab_ins:
    d = result.get("insider_data", {})
    if d:
        tiles([("Open-market buys", f'{d["buys"]} · {money(d["buy_value"])}'),
               ("Open-market sales", f'{d["sells"]} · {money(d["sell_value"])}'),
               ("Window", f'Last {d["days"]} days')])
        if d["trades"]:
            rows = "".join(
                f"<tr><td>{escape(when)}</td><td>{escape(name)}</td><td>{escape(role)}</td>"
                f"<td class='{'up' if kind == 'Buy' else 'down'}'>{kind}</td>"
                f"<td>{sh:,.0f}</td><td>{money(val)}</td></tr>"
                for kind, when, name, role, sh, val in d["trades"][:15])
            st.markdown(f"""
            <table class="fin"><tr><th>Date</th><th>Insider</th><th>Role</th><th>Type</th>
            <th>Shares</th><th>Value</th></tr>{rows}</table>""", unsafe_allow_html=True)
        st.markdown('<p class="note">Executive sales are often pre-planned or for taxes; '
                    'open-market buys are rarer and usually a stronger signal.</p>',
                    unsafe_allow_html=True)
    else:
        st.code(result["insiders"], language=None)

with tab_src:
    for name, filed, url in result["filings"]:
        st.markdown(f"- **{name}**, filed {filed}: [view on SEC.gov]({url})")
    st.caption("Market data from Yahoo Finance via yfinance.")
