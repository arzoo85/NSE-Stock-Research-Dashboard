# Stage 1 — MCP fundamentals

MCP (Model Context Protocol) standardizes how an AI host discovers and accesses external context.

- **Host:** the application used by the person (this dashboard).
- **Client:** protocol component in the host that connects to an MCP server.
- **Server:** publishes capabilities.
- **Tools:** callable operations with validated input schemas (e.g. historical prices).
- **Resources:** addressable read-only context, identified by URIs.
- **Prompts:** reusable prompt templates.
- **Discovery:** client lists tools/resources/prompts rather than assuming names.
- **Transports:** stdio for a local subprocess; Streamable HTTP for remote endpoints. SSE is legacy.

Lifecycle: open transport -> create `ClientSession` -> initialize -> list tools -> call selected tool -> close async contexts. The project uses Streamable HTTP for NSE and stdio for its local demonstration server.
