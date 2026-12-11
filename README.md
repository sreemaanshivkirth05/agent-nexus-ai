# Agent Nexus AI

**Public release v0.1.0 · 10% of the planned roadmap · Batches 1–3 of 30**

Agent Nexus AI is an enterprise multi-agent AI orchestration platform in development. The long-term vision is to give teams a governed place to configure agents, connect models and tools, automate workflows, and review results across tenant boundaries. This release delivers the API and data foundation for that work.

## Implemented in v0.1.0

- FastAPI gateway with health, readiness, service metadata, OpenAPI, and request correlation.
- PostgreSQL 17 with pgvector, async SQLAlchemy, and two Alembic migrations. The vector extension is enabled for future use.
- Username and password authentication with Argon2id, short-lived JWTs, rotating refresh sessions, and revocation.
- Organization and workspace management, invitations, membership roles, and ownership transfer.
- Tenant-scoped authorization and PostgreSQL row-level security. Tenant audit events are append-only for the application role.

## Architecture

```mermaid
flowchart LR
    Client[API client] --> API[FastAPI gateway]
    API --> Auth[Authentication and role checks]
    Auth --> DB[(PostgreSQL 17 and pgvector)]
    API --> Logs[Structured request logs]
    Migrations[Alembic migrator] --> DB
```

The gateway uses a restricted SQL role. It verifies identity and membership before setting the tenant for a database transaction. A separate migrator applies schema changes. [Architecture](docs/ARCHITECTURE.md) · [Authentication](docs/AUTHENTICATION.md) · [Authorization](docs/AUTHORIZATION.md)

## Stack

| Layer | Technology |
| --- | --- |
| Gateway | Python 3.12, FastAPI, Uvicorn, Pydantic Settings |
| Data | PostgreSQL 17, pgvector, SQLAlchemy, asyncpg, Psycopg, Alembic |
| Identity | Argon2id, PyJWT, HttpOnly refresh cookies |
| Local development | Docker Compose, Pytest, Ruff |

## Installation

Clone the repository and run the following from its root in PowerShell. The gateway starts on loopback in standalone mode.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\scripts\Start-NexusGateway.ps1
```

Open `http://127.0.0.1:8000/docs` or request `/health/live`. To enable PostgreSQL and authentication, start the development profile, apply migrations, and configure the restricted runtime URL. The guides show how to generate local credentials and keep them outside Git. [PostgreSQL setup](docs/DATABASE_SETUP.md) · [Authentication setup](docs/AUTHENTICATION.md)

## Testing

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -m 'not postgres'
```

Use the disposable database profile and set both test connection URLs to run `python -m pytest` with the PostgreSQL cases. That suite exercises migrations, tenant isolation, permissions, session rotation, and audit records. [Integration test setup](docs/DATABASE_SETUP.md#disposable-integration-tests) · [Security test matrix](docs/SECURITY_TEST_MATRIX.md)

## Roadmap

| Public status | Scope |
| --- | --- |
| Released · Batches 1–3 | Gateway, database, tenant security, and audit foundation |
| Planned · Batches 4–30 | Web UI, agent and workflow execution, tool and knowledge integration, evaluations, observability, and production operations |

**Planned framework and protocol integrations** include LangChain and LangGraph, MCP, OpenAI Agents SDK, Google ADK, Microsoft Agent Framework, and A2A. These items describe the project vision. The public API in v0.1.0 contains the foundation listed above.
