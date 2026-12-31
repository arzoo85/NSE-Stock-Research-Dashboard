# NSE Stock Research Dashboard

Educational local starter: Streamlit + FastAPI + Python + MCP Python SDK + Pandas + Plotly. It discovers tools on NSE's two published MCP endpoints, retrieves daily equity data, calculates SMA20/SMA50, daily and cumulative returns, volume trends, charts results, creates a grounded explanation and saves a timestamped JSON report.

**Compliance:** Personal, informational and educational use only. Not investment advice or a trading signal. No trading execution, redistribution or commercial use. NSE's MCP data is subject to NSE's current Terms of Use and disclaimer. Verify the official NSE terms before any wider use: https://www.nse.in/nse-mcp

The dashboard uses a warm beige theme with a locally generated NSE market illustration, maroon action buttons, and cream-colored research inputs.

## Setup (Python 3.11+)

Windows PowerShell:
```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```
macOS/Linux:
```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```
Edit `.env`. Add `OPENAI_API_KEY` to enable LLM tool selection and narrative generation. Without it, deterministic tool selection and a factual explanation are used.

## Learning path / run stages

1. **MCP fundamentals:** read `docs/01_mcp_fundamentals.md` (client, server, tools, resources, prompts, discovery, transports).
2. **Connect and discover NSE tools:**
   ```bash
   python -m src.stages.stage2_list_nse_tools
   ```
3. **Fetch historical data:**
   ```bash
   python -m src.stages.stage3_fetch_data --symbol TCS --days 365
   ```
4. **Agent tool selection:**
   ```bash
   python -m src.stages.stage4_agent --query "Fetch historical prices and volume for TCS"
   ```
5. **Run your own analytical MCP server (stdio):**
   ```bash
   python -m src.stages.stage5_run_analytics_server
   ```
6. **Full application:** terminal 1:
   ```bash
   uvicorn src.api:app --reload --port 8000
   ```
   terminal 2:
   ```bash
   streamlit run streamlit_app.py
   ```
   API docs: http://127.0.0.1:8000/docs

Example dashboard query:
`Analyse TCS. Show its historical performance, moving averages, volume trend and compare it with Infosys.`

The parser recognizes configured company names and ticker aliases. TCS and Infosys map to `TCS` and `INFY`; a generic Tata Motors query includes both current listings, `TMPV` and `TMCV`, while specifying Passenger Vehicles or Commercial Vehicles selects one. Use **Search NSE** in the dashboard to find other companies or ticker keywords. Selecting one or more matches immediately loads their latest quote through the matching live NSE MCP quote tool; no research question is required for this quote. Stock symbols in result tables are clickable links to the official NSE equity details pages. Current values for recognized indices (including Bank Nifty, Bank 50, and NIFTY 50) are fetched from NSE individually and displayed together in a table with the NSE timestamp. Enter a research question and choose **Analyse** for deeper analysis. Quarterly financial results require a compatible company-results tool in the live NSE MCP catalogue; when none is available, the dashboard reports that instead of using unrelated index data. Default lookback is 365 calendar days. Dashboard shows close/SMA20/SMA50, volume, and normalized comparison (each first close = 100).

Company selection is optional for supported market-wide screens. Prompts such as `Identify stocks outperforming Nifty in the last 3 months` use NSE's stock-vs-index feed, while an explicit market-performance question shows current Nifty 50 constituents ranked against the index. Single-direction top-gainer or top-loser questions pass the corresponding `gain` or `loss` value to NSE's movers tool; a combined top-gainers-and-losers question uses NSE's both-direction market-movers feed and displays each requested top-N list separately. Questions about today's market breadth or sentiment use NSE's market-breadth feed and live market wrap, showing advances, declines, the advance/decline ratio, Nifty 50 and India VIX with their as-of time. The descriptive breadth signal follows the thresholds published with NSE's tool and is not a forecast. `Identify stocks witnessing unusual volume activity` uses NSE's top-volume feed and compares each candidate's latest volume with its 30-trading-day average; it screens up to the 50 highest-volume stocks, not every NSE listing. `Find stocks approaching 52 week high` uses NSE's live equity feed, screening for prices within 5% of the reported 52-week high. The market-wide equity feed returns at most 500 instruments and may include exchange-traded products, so it is not an exhaustive listing of all NSE stocks.

Questions about whether the NSE market is open use the NSE open-bell feed and regular weekday cash-market hours (09:15–15:30 IST). The dashboard reports an unconfirmed status rather than assuming the market is closed if the feed is not live during those hours.

Other questions are matched against the live NSE MCP tool catalogue and the selected tool's input schema, then the returned NSE data is shown with its source tool and arguments. This catalogue-driven path works without an OpenAI key; it does not invent answers, substitute an unrelated report, or claim to support data that the connected NSE tools do not expose. For a company-specific question requiring an unrecognized ticker, the app attempts an NSE symbol lookup and asks for a selection if the match is ambiguous. Requests for investment recommendations are answered with factual NSE research alternatives rather than stock picks. Governance disclosures remain company-specific.

Questions about highest turnover use NSE's daily traded-value feed and return up to five ranked symbols for the requested period. Multi-day totals sum only each day's top 50 returned instruments; the report labels this as an observed, incomplete screen, not an exhaustive monthly turnover ranking. The current month is reported month-to-date.

For governance questions, the dashboard searches NSE's official corporate-announcements feed for the selected company and lookback period. It displays matching announcement descriptions, NSE-provided summaries, and links to original filings. Matches are keyword-based and are not findings of wrongdoing; no match does not prove that no issue exists. For companies not recognized by name in the query, use **Search NSE** and select the company's ticker.

New company searches preserve selected tickers and add a unique match to the selection. Use **Clear selected companies** to clear the selection.

## API

`POST /research` body:
```json
{"query":"Analyse TCS and compare with Infosys","symbols":["TCS","INFY"],"period_days":365}
```
`GET /health`; `GET /mcp/tools`.

## Design choices

A direct OpenAI API is used optionally for historical-tool selection and grounded narrative generation; no OpenAI key is required for catalogue-driven NSE tool matching. MCP handles tool discovery and invocation; the LLM never supplies market metrics. Pandas calculates every displayed historical metric before the LLM receives those metrics as its only numerical evidence.

## Limitations

- NSE tool names, schemas and payload shapes can evolve. Run Stage 2 first. `src/nse_data.py` contains schema argument mapping and response normalization extension points.
- History requests are paginated in up-to-three-month chunks when the NSE tool provides a `next_end_date`. If NSE cannot resolve an older chunk after returning earlier data, the dashboard keeps the available history and warns that the requested lookback is incomplete; a failure on the first chunk is still reported as an error.
- Common date/close/volume key aliases are supported; inspect the real response and extend aliases if required.
- Governance disclosures are fetched from NSE's official corporate-announcements feed, not the connected MCP catalogue. The search matches announcement titles, descriptions, and NSE-provided summaries; it does not read every linked attachment or determine whether an allegation is substantiated.
- Data may be delayed, incomplete or corrected. No execution, signals, targets, alerts, publishing or redistribution features are included.
