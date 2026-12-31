import argparse,asyncio,json
from src.mcp_client import NSEConnection
from src.agent import select_tool_with_llm
from src.nse_data import choose_history_tool,build_tool_arguments
async def main(query):
    async with NSEConnection() as c:
        tools=await c.list_tools(); sym="TCS" if "tcs" in query.lower() else "INFY"
        choice=select_tool_with_llm(query,sym,tools); tool=choose_history_tool(tools,choice)
        if not choice or not choice.get("tool_name"):
            choice={"server":tool["server"],"tool_name":tool["name"],"arguments":build_tool_arguments(tool,sym,365)}
        print(json.dumps({"selected_tool":tool,"agent_choice":choice},indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--query",required=True); asyncio.run(main(p.parse_args().query))
