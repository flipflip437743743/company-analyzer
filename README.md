# Company Analyzer

An AI-powered equity research tool. Enter a stock ticker and get a one-page
investment snapshot built from official SEC filings.

**What it analyzes**

- Last two annual reports (10-K): business changes, new and removed risks, management tone
- Latest quarterly report (10-Q) and earnings press release (8-K)
- Official financials from SEC XBRL data, with year-over-year changes
- Share price, market cap, P/E and price-to-sales
- Insider buying and selling (Form 4)

**Accuracy approach:** Every number in the financials table comes directly from the
SEC's structured data, not from the AI. The AI is instructed to use only verified
figures and to write "not found" rather than guess.

**Built with:** Python, Streamlit, the Claude API, SEC EDGAR APIs and yfinance.

*For educational purposes only. Not investment advice.*
