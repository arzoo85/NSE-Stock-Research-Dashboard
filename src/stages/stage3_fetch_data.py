import argparse,asyncio
from src.mcp_client import NSEConnection
from src.nse_data import fetch_symbol
from src.analysis import calculate_metrics
from src.agent import select_tool_with_llm
async def main(sym,days):
    async with NSEConnection() as c:
        tools=await c.list_tools(); choice=select_tool_with_llm(f"Fetch historical prices and volume for {sym}",sym,tools)
        df,t=await fetch_symbol(sym,days,c,tools,choice); _,m=calculate_metrics(df)
        print("Tool:",t["server"],t["name"]); print(df.tail().to_string(index=False)); print(m)
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--symbol",default="TCS"); p.add_argument("--days",type=int,default=365)
    a=p.parse_args(); asyncio.run(main(a.symbol.upper(),a.days))
