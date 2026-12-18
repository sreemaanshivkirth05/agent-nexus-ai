# Agent architecture

The gateway authenticates the caller, checks organization and workspace access, and writes a versioned request to PostgreSQL. A separate Python 3.12 worker claims work from PostgreSQL using a restricted database login. The worker runs a real LangGraph graph and writes safe, ordered events and typed results. The frontend reads both through the authenticated gateway.

| Agent | Responsibility |
| --- | --- |
| Supervisor | Runs the state graph, enforces budgets, and assembles the outcome with available results and limitations. |
| Planner | Produces a typed plan, assumptions, dependencies, expected outputs, and clarification needs. The provider is explicit and independent validation follows planning. |
| Task Router | Resolves approved capabilities to two local read-only handlers, checks dependencies, and records concise routing events. |
| Quality Reviewer | Checks completion and evidence and independently verifies numerical outputs with decimal arithmetic. Issues can trigger a bounded revision. |

The two supported task capabilities are workspace context and numerical summary. Workspace context comes from the workspace snapshot authorized by the gateway. Numerical summary uses supplied numbers. OpenAI Research, Google ADK Analytics and Microsoft Operations appear as future integrations. Internal contracts and a routing boundary allow those services to run in separate environments when implemented. MCP and A2A are future integration milestones.

Source files [Gateway routes](../apps/gateway/agents.py), [Supervisor and roles](../agents/supervisor-langgraph/supervisor/graph.py), [Provider interface](../agents/supervisor-langgraph/supervisor/providers.py), [Worker](../agents/supervisor-langgraph/supervisor/worker.py), [Shared contracts](../shared/agent/contracts.py).
