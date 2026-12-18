# MCP architecture

The browser uses the authenticated gateway under an organization and workspace. The gateway persists approved server observations, schemas, workspace policy and manual invocation metadata. A LangGraph worker uses the same official SDK client for its numeric capability. Each of the four MCP services is a separately runnable loopback process.

```mermaid
sequenceDiagram
    participant Browser
    participant Host as Gateway or LangGraph worker
    participant PG as PostgreSQL
    participant MCP as Approved MCP server
    Browser->>Host: Authorized workspace request or task
    Host->>PG: Resolve identity, schema and policy
    Host->>MCP: tools/list over Streamable HTTP
    MCP-->>Host: Tool schemas
    Host->>Host: Validate arguments and fingerprint
    Host->>MCP: tools/call with audience and tool-bound authorization
    MCP->>PG: Recheck workspace, role, tool policy and any execution lease
    MCP-->>Host: Structured result or safe tool error
    Host->>PG: Record invocation metadata
    Host-->>Browser: Authorized result and request ID
```

The server types are Business Analytics, Business Database, Document Processing and Workspace Files. Discovery persists schemas but health is an observation, which can become stale. Registry service identifiers are centrally defined. Workspace administrators control server and tool enablement. Tools require explicit enablement tied to the discovered fingerprint. Each call rechecks the current schema. Future servers and external registration remain planned.

Source [shared catalog](../shared/mcp/catalog.py), [protocol client](../shared/mcp/client.py), [MCP servers](../services/mcp_runtime/server.py), [gateway](../apps/gateway/mcp.py), [LangGraph adapter](../agents/supervisor-langgraph/supervisor/mcp_router.py).
