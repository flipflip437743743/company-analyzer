# Company Analyzer: analysis engine used by app.py (the website)
# New in v3:
#   - Latest quarterly report (10-Q), so the analysis is current
#   - Latest earnings press release (8-K, Item 2.02) for results and guidance
#   - Stock price and valuation: price, 1-year return, market cap, P/E, P/S
#   - Insider trading: open-market buys and sells by executives (Form 4)
# Kept from v2: official SEC financials table + this-year-vs-last-year 10-K comparison
#
# FIRST CELL in Colab:   !pip install anthropic beautifulsoup4 yfinance
# Keep your ANTHROPIC_API_KEY in Colab Secrets, as before.

import re
import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta
import requests
from bs4 import BeautifulSoup
import anthropic

SEC_EMAIL = "your.email@example.com"   # set by configure() in the web app
HEADERS = {"User-Agent": f"Company-Analyzer student project {SEC_EMAIL}"}
_API_KEY = None


def configure(sec_email, api_key):
    """Called by the web app with values from its secrets."""
    global SEC_EMAIL, _API_KEY
    SEC_EMAIL = sec_email
    HEADERS["User-Agent"] = f"Company-Analyzer student project {sec_email}"
    _API_KEY = api_key
MODEL = "claude-sonnet-5-5"
SECTION_LIMIT = 30000   # characters kept per section (keeps cost down)


# =====================================================================
# SEC helpers
# =====================================================================

def sec_get(url):
    time.sleep(0.12)   # the SEC allows max 10 requests per second
    r = requests.get(url, headers=HEADERS)
    r.raise_for_status()
    return r


def get_cik(ticker):
    companies = sec_get("https://www.sec.gov/files/company_tickers.json").json()
    for c in companies.values():
        if c["ticker"].upper() == ticker.upper():
            return str(c["cik_str"]).zfill(10), c["title"]
    raise ValueError(f"Ticker {ticker} not found")


_submissions = {}

def get_filings(cik, forms, how_many, since=None, item=None):
    """Most recent filings of the given form types (newest first)."""
    if cik not in _submissions:
        _submissions[cik] = sec_get(f"https://data.sec.gov/submissions/CIK{cik}.json").json()
    recent = _submissions[cik]["filings"]["recent"]
    items = recent.get("items", [""] * len(recent["form"]))
    results = []
    for form, acc, doc, filed, its in zip(recent["form"], recent["accessionNumber"],
                                          recent["primaryDocument"], recent["filingDate"], items):
        if since and filed < since:
            break
        if form not in forms or (item and item not in (its or "")):
            continue
        folder = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
        results.append({"form": form, "filed": filed, "folder": folder, "doc": doc,
                        "url": folder + doc})
        if len(results) == how_many:
            break
    return results


def get_text(url):
    html = sec_get(url).text
    text = BeautifulSoup(html, "html.parser").get_text(" ")
    return re.sub(r"\s+", " ", text)


def get_section(text, start, end):
    """Text between two headings; the longest match skips the table of contents."""
    pattern = rf"{start}[\.\s:]+(.*?){end}[\.\s:]"
    matches = re.findall(pattern, text, flags=re.IGNORECASE | re.DOTALL)
    return max(matches, key=len)[:SECTION_LIMIT] if matches else ""


# =====================================================================
# 1. Official financials (SEC XBRL data)
# =====================================================================

METRICS = [
    ("Revenue", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                 "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax"],
     "USD", False),
    ("Operating income", ["OperatingIncomeLoss"], "USD", False),
    ("Net income", ["NetIncomeLoss", "ProfitLoss"], "USD", False),
    ("Diluted EPS", ["EarningsPerShareDiluted"], "USD/shares", False),
    ("Operating cash flow", ["NetCashProvidedByUsedInOperatingActivities"], "USD", False),
    ("Cash", ["CashAndCashEquivalentsAtCarryingValue"], "USD", True),
    ("Total assets", ["Assets"], "USD", True),
    ("Long-term debt", ["LongTermDebtNoncurrent", "LongTermDebt"], "USD", True),
]


def last_two_years(facts, tags, unit, instant):
    best = []
    for tag in tags:
        rows = facts["facts"].get("us-gaap", {}).get(tag, {}).get("units", {}).get(unit, [])
        by_end = {}
        for r in rows:
            if r.get("form") != "10-K":
                continue
            if not instant:
                if "start" not in r:
                    continue
                days = (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days
                if not 350 <= days <= 380:
                    continue
            old = by_end.get(r["end"])
            if old is None or r["filed"] > old["filed"]:
                by_end[r["end"]] = r
        years = sorted((end, r["val"]) for end, r in by_end.items())[-2:]
        if years and (not best or years[-1][0] > best[-1][0]):
            best = years
    return best


def money(value, unit="USD"):
    if unit == "USD/shares":
        return f"${value:,.2f}"
    if abs(value) >= 1e9:
        return f"${value / 1e9:,.1f}B"
    return f"${value / 1e6:,.0f}M"


def financials(facts):
    """Returns (table text, {metric: latest value})."""
    lines, latest, rows = [], {}, []
    for name, tags, unit, instant in METRICS:
        years = last_two_years(facts, tags, unit, instant)
        if len(years) < 2:
            lines.append(f"{name:<20} not reported in a comparable form")
            rows.append({"metric": name, "prior": None, "latest": None, "change": None})
            continue
        (end0, v0), (end1, v1) = years
        latest[name] = v1
        pct = (v1 - v0) / abs(v0) * 100 if v0 else None
        change = f"{pct:+.1f}%" if pct is not None else "n/a"
        lines.append(f"{name:<20} {money(v0, unit):>10} ({end0})  ->  "
                     f"{money(v1, unit):>10} ({end1})   {change}")
        rows.append({"metric": name, "prior": money(v0, unit), "prior_end": end0,
                     "latest": money(v1, unit), "latest_end": end1, "change": pct})
    return "\n".join(lines), latest, rows


def shares_outstanding(facts):
    """Total shares from the cover page of the latest filing (adds up share classes)."""
    rows = facts["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding", {}) \
                         .get("units", {}).get("shares", [])
    if not rows:
        return None
    newest = max(rows, key=lambda r: (r["filed"], r["end"]))
    return sum(r["val"] for r in rows
               if r["accn"] == newest["accn"] and r["end"] == newest["end"])


# =====================================================================
# 2. Stock price and valuation
# =====================================================================

def valuation(ticker, facts, latest):
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker.replace(".", "-")).history(period="1y")
        price, start = hist["Close"].iloc[-1], hist["Close"].iloc[0]
    except Exception as e:
        return f"Market data unavailable ({e})", {}

    m = {"price": price, "return_1y": (price / start - 1) * 100,
         "low": hist["Low"].min(), "high": hist["High"].max()}
    lines = [f"{'Share price':<22} ${price:,.2f}",
             f"{'1-year return':<22} {(price / start - 1) * 100:+.1f}%",
             f"{'52-week range':<22} ${hist['Low'].min():,.2f} - ${hist['High'].max():,.2f}"]
    shares = shares_outstanding(facts)
    if shares:
        mcap = price * shares
        m["market_cap"] = mcap
        lines.append(f"{'Market cap':<22} {money(mcap)}")
        if latest.get("Revenue"):
            m["ps"] = mcap / latest["Revenue"]
            lines.append(f"{'Price / sales':<22} {m['ps']:.1f}x")
    eps = latest.get("Diluted EPS")
    if eps and eps > 0:
        m["pe"] = price / eps
        lines.append(f"{'P/E (last fiscal yr)':<22} {m['pe']:.1f}x")
    elif eps is not None:
        lines.append(f"{'P/E':<22} n/a (company lost money)")
    return "\n".join(lines), m


# =====================================================================
# 3. Insider trading (Form 4)
# =====================================================================

def insider_activity(cik, days=180, max_filings=40):
    since = (date.today() - timedelta(days=days)).isoformat()
    buys, sells = [], []
    for f in get_filings(cik, ["4"], max_filings, since=since):
        try:
            xml_url = f["folder"] + f["doc"].split("/")[-1]   # raw XML, not the web view
            root = ET.fromstring(sec_get(xml_url).content)
        except Exception:
            continue
        name = root.findtext("reportingOwner/reportingOwnerId/rptOwnerName", "Unknown")
        role = root.findtext("reportingOwner/reportingOwnerRelationship/officerTitle")
        if not role:
            is_dir = root.findtext("reportingOwner/reportingOwnerRelationship/isDirector", "")
            role = "Director" if is_dir.strip() in ("1", "true") else "Other insider"
        for t in root.findall("nonDerivativeTable/nonDerivativeTransaction"):
            code = t.findtext("transactionCoding/transactionCode")
            if code not in ("P", "S"):   # P = open-market buy, S = open-market sale
                continue
            shares = float(t.findtext("transactionAmounts/transactionShares/value") or 0)
            price = float(t.findtext("transactionAmounts/transactionPricePerShare/value") or 0)
            when = t.findtext("transactionDate/value", "")
            (buys if code == "P" else sells).append((when, name, role, shares, shares * price))

    def total(rows):
        return sum(r[4] for r in rows)

    lines = [f"Last {days} days (up to {max_filings} most recent Form 4 filings):",
             f"  Open-market BUYS:  {len(buys):>3} trades, {money(total(buys))}",
             f"  Open-market SALES: {len(sells):>3} trades, {money(total(sells))}"]
    for label, rows in (("Largest buys", buys), ("Largest sales", sells)):
        if rows:
            lines.append(f"  {label}:")
            for when, name, role, sh, val in sorted(rows, key=lambda r: -r[4])[:3]:
                lines.append(f"    {when}  {name} ({role}): {sh:,.0f} shares, {money(val)}")
    data = {"days": days, "buys": len(buys), "buy_value": total(buys),
            "sells": len(sells), "sell_value": total(sells),
            "trades": sorted([("Buy",) + r for r in buys] + [("Sale",) + r for r in sells],
                             key=lambda r: r[1], reverse=True)}
    return "\n".join(lines), data


# =====================================================================
# 4. Text from filings
# =====================================================================

def tenk_sections(url):
    text = get_text(url)
    return {"Business": get_section(text, r"Item\s*1", r"Item\s*1A"),
            "Risk Factors": get_section(text, r"Item\s*1A", r"Item\s*1B"),
            "MD&A": get_section(text, r"Item\s*7", r"Item\s*7A")}


def tenq_mdna(url):
    return get_section(get_text(url), r"Item\s*2", r"Item\s*3")


def earnings_release(filing):
    """The press release is usually Exhibit 99.1 inside the 8-K."""
    index = sec_get(filing["folder"] + "index.json").json()
    names = [i["name"] for i in index["directory"]["item"]]
    exhibits = sorted(n for n in names
                      if re.search(r"ex-?99", n, re.I) and n.lower().endswith((".htm", ".html", ".txt")))
    url = filing["folder"] + (exhibits[0] if exhibits else filing["doc"])
    return url, get_text(url)[:SECTION_LIMIT]


# =====================================================================
# 5. Ask Claude for the investment snapshot
# =====================================================================

def build_report(company, ticker, table, market, insiders, new_k, old_k, tenq, release):
    def sections(label, filed, secs):
        return "\n\n".join(f"=== {label} 10-K (filed {filed}) — {n} ===\n{b}" for n, b in secs.items())

    extra = ""
    if tenq:
        extra += f"\n\n=== LATEST 10-Q (filed {tenq[0]}) — MD&A ===\n{tenq[1]}"
    if release:
        extra += f"\n\n=== LATEST EARNINGS PRESS RELEASE (filed {release[0]}) ===\n{release[1]}"

    prompt = f"""You are an equity research analyst writing a one-page investment
snapshot of {company} ({ticker}). Use these headings:

1. Snapshot: what the company does and where it stands today (3 sentences)
2. Latest quarter: results and any guidance from the 10-Q and earnings release
3. Annual numbers: explain the biggest changes in the verified table
4. Valuation: is the stock priced high or low relative to its growth and
   profitability? Use only the market data given.
5. What changed this year: business shifts, new or removed risks, management tone
6. Insider activity: what it does and doesn't tell us (note that executive
   sales are often pre-planned or for taxes, while open-market buys are rarer)
7. Bull case vs. bear case (3 points each)
8. Three questions to investigate next

Rules: use ONLY numbers from the verified sections or quoted in the filings.
Never invent figures. If something isn't in the material, write "not found".
Under 900 words. End with: "For educational purposes, not investment advice."

VERIFIED ANNUAL FINANCIALS (SEC XBRL data):
{table}

MARKET DATA:
{market}

INSIDER TRADING (SEC Form 4):
{insiders}
{extra}

{sections("THIS YEAR'S", new_k[0], new_k[1])}

{sections("LAST YEAR'S", old_k[0], old_k[1])}"""

    client = anthropic.Anthropic(api_key=get_api_key())
    # max_tokens covers Claude's thinking AND the written report, so it needs room
    reply = client.messages.create(model=MODEL, max_tokens=16000,
                                   messages=[{"role": "user", "content": prompt}])
    report = "".join(b.text for b in reply.content if b.type == "text")
    if reply.stop_reason == "max_tokens":
        report += "\n\n[Report was cut off: raise max_tokens in build_report]"
    return report


def get_api_key():
    if _API_KEY:
        return _API_KEY
    try:
        from google.colab import userdata
        return userdata.get("ANTHROPIC_API_KEY")
    except ImportError:
        import os
        return os.environ["ANTHROPIC_API_KEY"]


# =====================================================================
# Run it: returns everything as a dictionary so the website can show it
# =====================================================================

def analyze(ticker, log=print):
    ticker = ticker.strip().upper()
    cik, company = get_cik(ticker)
    log(f"Found {company}")

    facts = sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json").json()
    table, latest, fin_rows = financials(facts)
    log("Pulled official financials from the SEC")

    market, market_data = valuation(ticker, facts, latest)
    log("Got stock price and valuation")

    insiders, insider_data = insider_activity(cik)
    log("Checked insider trading")

    tenks = get_filings(cik, ["10-K"], 2)
    if len(tenks) < 2:
        raise ValueError(f"Need two 10-Ks to compare; found {len(tenks)} for {ticker}")
    filings = [("10-K (this year)", tenks[0]["filed"], tenks[0]["url"]),
               ("10-K (last year)", tenks[1]["filed"], tenks[1]["url"])]
    new_k = (tenks[0]["filed"], tenk_sections(tenks[0]["url"]))
    old_k = (tenks[1]["filed"], tenk_sections(tenks[1]["url"]))
    log("Read the last two annual reports")

    tenq = None
    q = get_filings(cik, ["10-Q"], 1, since=tenks[0]["filed"])
    if q:
        tenq = (q[0]["filed"], tenq_mdna(q[0]["url"]))
        filings.append(("10-Q (latest quarter)", q[0]["filed"], q[0]["url"]))

    release = None
    e = get_filings(cik, ["8-K"], 1, item="2.02")
    if e:
        url, text = earnings_release(e[0])
        release = (e[0]["filed"], text)
        filings.append(("Earnings release (8-K)", e[0]["filed"], url))
    log("Read the latest quarter and earnings release")

    log("Claude is writing the report (about a minute)...")
    report = build_report(company, ticker, table, market, insiders,
                          new_k, old_k, tenq, release)
    return {"ticker": ticker, "company": company, "financials": table,
            "market": market, "insiders": insiders, "filings": filings,
            "report": report, "fin_rows": fin_rows,
            "market_data": market_data, "insider_data": insider_data}


if __name__ == "__main__":   # still works in Colab or the terminal
    result = analyze("NKE")
    for key in ("financials", "market", "insiders", "report"):
        print(f"\n{key.upper()}\n{result[key]}")
