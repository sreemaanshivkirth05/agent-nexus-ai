# Agent Nexus AI

**Public release v0.2.0 · 20% of the 30-batch roadmap · Batches 1–6**

Agent Nexus AI is an enterprise platform for teams to configure, connect, and operate AI agents with tenant-scoped access. The long-term roadmap includes durable workflows, governed model and tool access, evaluations, and human review. This release adds the web application, a local agent runtime, and workspace tools.

## What works today

- FastAPI gateway with OpenAPI, readiness probes and request IDs. PostgreSQL 17 and pgvector provide the data foundation with four Alembic migrations.
- Next.js workspace interface for first-party sign-in, organizations, workspaces, invitations, membership, session management, audit and service health.
- Isolated LangChain and LangGraph worker for typed plans, numeric summaries and workspace context. Authorized users can view results, replay recorded events, provide clarification and cancel runs.
- Four local MCP servers for analytics, synthetic business data, document processing and managed-file metadata. Workspace administrators discover servers and authorize reviewed tools. The Playground, data explorer, document library and invocation history show actual gateway data.
- Deterministic test mode and optional Ollama inference using an existing local model. Ollama availability is reported separately from gateway health.

## Additions on main

- The gateway limits login attempts by client and normalized account name. Authenticated requests have separate per-account read and write budgets. Limits apply to each gateway process.
- Structured gateway logging emits reviewed event names and validated request IDs, HTTP status codes and durations.
- Python modules provide evidence-linked research report exports (Markdown, PDF and DOCX), deterministic forecasting with holdout backtesting, operations policy evaluation, scoped A2A grant validation and bounded workflow graph validation. These modules are importable building blocks. The public application retains the Batches 1–6 workflow and UI scope.

The latest tagged release remains v0.2.0. Six of 30 roadmap batches are complete on the public branch (20%).

## Architecture

```mermaid
flowchart LR
    UI[Next.js workspace] --> API[FastAPI gateway]
    API --> DB[(PostgreSQL with pgvector)]
    Worker[Isolated LangGraph worker] --> DB
    API --> MCP[Four local MCP servers]
    Worker -->|Approved numeric tool| MCP
    MCP -->|Restricted reads| DB
    MCP --> Files[Managed local files]
    Worker -->|Optional inference| Ollama[Local Ollama]
```

The gateway verifies identity and permissions before setting transaction tenant scope. The worker and MCP reader use separate database roles. The tool invocation path checks workspace policy, the approved schema fingerprint and the service identity. [Architecture](docs/ARCHITECTURE.md) · [Agent security](docs/AGENT_SECURITY.md) · [MCP security](docs/MCP_SECURITY.md)

## Local setup on Windows

Install Python 3.12, Node.js 24 or 26, and Docker Desktop. From the cloned repository root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
npm.cmd --prefix apps/frontend ci
```

Start PostgreSQL and apply migrations using the dedicated migration URL. In a separate PowerShell session, inject the restricted runtime URL and launch the gateway with `-LocalAuth`. Launch the frontend in a third session and open `http://127.0.0.1:3000`. The guides cover credential generation, the exact commands, and how to add the optional worker and MCP servers. [PostgreSQL setup](docs/DATABASE_SETUP.md) · [Frontend setup](docs/FRONTEND_SETUP.md) · [LangGraph runtime](docs/AGENT_RUNTIME_SETUP.md) · [MCP server setup](docs/MCP_SERVER_SETUP.md)

## Verification

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -m 'not postgres'
npm.cmd --prefix apps/frontend run lint
npm.cmd --prefix apps/frontend run test
npm.cmd --prefix apps/frontend run build
```

Use the disposable test database for full Pytest verification. Run the production frontend, gateway, worker, and four MCP servers on isolated loopback ports for Chromium. [Testing strategy](docs/TESTING_STRATEGY.md) · [Release development log](docs/DEVELOPMENT_LOG.md)

## Public roadmap

| Status | Scope |
| --- | --- |
| Released in v0.1.0 | Gateway, database, organization and workspace security, and audit |
| Added in v0.2.0 | Enterprise frontend, authentication and tenant UI, LangChain and LangGraph orchestration, and MCP server discovery and authorization |
| Planned for public releases | OpenAI Agents SDK, Google ADK, Microsoft Agent Framework, A2A, unified model routing, durable workflows, visual authoring, evaluations and production operations |

The included agent tasks and MCP tools are bounded local capabilities. See the [roadmap](docs/DEVELOPMENT_ROADMAP.md) and [technical debt](docs/TECHNICAL_DEBT.md) for scope and limits.
