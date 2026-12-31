import os
from dotenv import load_dotenv
load_dotenv()
NSE_ENDPOINTS = {
    "bhavcopy": os.getenv("NSE_BHAVCOPY_MCP_URL", "https://mcp.nseindia.in/bhavcopy/cm/mcp"),
    "market": os.getenv("NSE_MARKET_MCP_URL", "https://mcp.nseindia.in/cmmkt/mcp"),
}
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
REPORTS_DIR = os.getenv("REPORTS_DIR", "reports")
DISCLAIMER = ("For personal, informational and educational use only. Not investment advice or a trading signal. "
"No trading execution, redistribution or commercial use. NSE MCP data is subject to NSE's current Terms of Use. "
"Verify official NSE terms before any wider use.")
