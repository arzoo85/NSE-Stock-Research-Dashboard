import asyncio,json
from src.mcp_client import NSEConnection
async def main():
    async with NSEConnection() as c:
        tools=await c.list_tools(); print(json.dumps(tools,indent=2))
        if not tools: print("No tools discovered; verify endpoint URL/network.")
if __name__=="__main__": asyncio.run(main())
