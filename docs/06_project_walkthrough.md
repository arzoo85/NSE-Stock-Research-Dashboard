# Stage 6 — end-to-end flow

Streamlit accepts the natural-language request. The parser maps aliases to NSE symbols. The MCP client connects to both NSE endpoints and lists tools. The optional LLM selects a historical-price tool using its description/schema; otherwise a heuristic selector is used. The selected tool is called and its payload normalized to date/close/volume. Pandas computes moving averages, returns, volume statistics and normalized comparison. Plotly renders the charts. The explanation model receives only the computed metrics; without an API key, a deterministic factual template is used. A timestamped JSON report is saved locally with the disclaimer.

Main extension point: `src/nse_data.py`. Run Stage 2, inspect actual live schemas and sample payloads, then update argument mapping and response key aliases to match NSE's current tool contract.
