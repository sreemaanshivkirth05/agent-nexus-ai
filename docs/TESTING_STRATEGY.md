# Testing strategy

Run Ruff, Pytest, frontend lint, Vitest and a Next.js production build before publishing. The PostgreSQL tests require a disposable test profile and separate runtime and migrator URLs. Run the LangGraph suite with its own Python environment. The suite uses a deterministic planner provider while still executing the real graph.

For Chromium, use a production build with the exact gateway origin, a disposable database, the actual gateway, the isolated worker and all four local MCP servers. Keep the registration limiter enabled. Run the groups separately if the local browser identity reaches the registration limit. Keep runtime data, browser traces and captures outside Git.

- [Disposable PostgreSQL](DATABASE_SETUP.md#disposable-integration-tests)
- [Frontend checks](FRONTEND_TESTING.md)
- [LangGraph setup](AGENT_RUNTIME_SETUP.md)
- [MCP integration tests](MCP_TESTING.md)
