# Learn MCP in Agent Nexus

MCP is a protocol that lets an application discover and call tools in another process. A **host**, here the gateway or LangGraph worker, applies its own permissions before using a **client** to talk to an approved **server**. The server publishes a catalog and implements the operations.

- **Discovery** asks for existing tools and their contracts using `tools/list`. The host hashes the protocol revision, tool name, input schema and output schema. The server can change its list. The host compares the current fingerprint before invoking a previously approved tool.
- **Invocation** sends typed arguments with `tools/call`. A successful result includes structured data and can include an evidence reference. The host verifies the output contract and records the outcome.
- **Tools** perform operations. **Resources** expose readable information by URI. **Prompts** expose reusable message templates. Analytics publishes one resource describing metrics and one prompt about reporting metric assumptions. Other servers expose tools.
- **JSON Schema** describes accepted fields and returned data. The playground builds inputs for simple schema fields and offers a validated JSON editor for more complex shapes.
- **Streamable HTTP** sends MCP JSON-RPC requests to the same loopback endpoint. Replies can stream for the life of the request. Closing the response stream is the protocol cancellation signal for this revision. The internal transport is independent of the browser REST API.
- **Stdio** frames MCP messages over a child process's input and output. The development entry point supports an approved analytics catalog subprocess. Tool invocation requires the authenticated HTTP service.

The client explicitly chooses revision **2026-07-28**. This revision sends version metadata on each request and does not require the handshake-era `initialize` sequence. The application sends catalog requests and tool calls using the SDK. Internal HTTP rejects the older transport lifecycle for these endpoints. The token identifies the host, names one server and tool when invoking, and expires after 15 seconds. The server checks authoritative workspace permissions and any execution lease again.

LangGraph passes the discovered numeric tool definition to the planner and uses the client to invoke the approved tool. Its reviewer independently checks the arithmetic. Future framework workers can reuse the same service contracts and client adapter. A2A is a separate protocol concerned with delegating tasks to other agents. The gateway REST routes are browser control-plane APIs.

To add a first-party server, add a reviewed server identity and explicit allowed tool names, implement typed operations in the server package, set least-privilege data access, and add transport, policy and failure tests. Update the registry migration, launcher, and visible frontend capabilities.

Read the [MCP lifecycle specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/lifecycle), [transport overview](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports), and [official Python SDK](https://pypi.org/project/mcp/2.3.0/). In this repo see [adapter](../shared/mcp/client.py), [server](../services/mcp_runtime/server.py), [workspace permissions](../apps/gateway/mcp.py), and [sequence diagram](MCP_ARCHITECTURE.md).
