from contextlib import AsyncExitStack
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from .settings import NSE_ENDPOINTS

class NSEConnection:
    def __init__(self):
        self.stack = AsyncExitStack()
        self.sessions = {}
    async def __aenter__(self):
        for key, url in NSE_ENDPOINTS.items():
            try:
                read, write, _ = await self.stack.enter_async_context(streamablehttp_client(url))
                session = await self.stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                self.sessions[key] = session
            except Exception as exc:
                print(f"[MCP] {key} connection failed ({url}): {exc}")
        return self
    async def __aexit__(self, *args):
        await self.stack.aclose()
    async def list_tools(self):
        out = []
        for server, session in self.sessions.items():
            result = await session.list_tools()
            for t in result.tools:
                out.append({"server": server, "name": t.name, "description": t.description or "",
                            "inputSchema": t.inputSchema or {}})
        return out
    async def call_tool(self, server, name, arguments):
        if server not in self.sessions:
            raise RuntimeError(f"NSE server {server} is not connected")
        return await self.sessions[server].call_tool(name, arguments)
