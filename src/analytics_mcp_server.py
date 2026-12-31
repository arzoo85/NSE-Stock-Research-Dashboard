from mcp.server.fastmcp import FastMCP
import pandas as pd
mcp=FastMCP("Local Stock Analytics")
@mcp.tool()
def analyze_ohlcv(records:list[dict])->dict:
    'Calculate SMA20/SMA50, daily returns and cumulative return from date/close/volume records.'
    df=pd.DataFrame(records)
    if not {"date","close"}.issubset(df.columns): raise ValueError("records require date and close")
    df["date"]=pd.to_datetime(df.date); df["close"]=pd.to_numeric(df.close)
    if "volume" not in df: df["volume"]=0
    df["sma20"]=df.close.rolling(20,min_periods=1).mean(); df["sma50"]=df.close.rolling(50,min_periods=1).mean()
    df["daily_return_pct"]=df.close.pct_change()*100
    return {"rows":int(len(df)),"first_close":float(df.close.iloc[0]),"latest_close":float(df.close.iloc[-1]),
            "cumulative_return_pct":float((df.close.iloc[-1]/df.close.iloc[0]-1)*100),
            "latest_sma20":float(df.sma20.iloc[-1]),"latest_sma50":float(df.sma50.iloc[-1])}
@mcp.resource("research://disclaimer")
def disclaimer()->str:
    'Educational-use disclaimer.'
    return "Personal educational use only. Not investment advice. No trading execution or redistribution."
if __name__=="__main__": mcp.run(transport="stdio")
