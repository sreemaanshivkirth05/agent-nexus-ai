# Development log

## v0.2.0 release preparation · 2026-12-18

Reconstructed the Batch 4–6 source and tests from the preserved development edits in a separate clone of `v0.1.0`. Retained the public gateway base and ended the migration chain at `0004_mcp_foundation`. Restored the workspace-level disabled signal in the MCP catalog while retaining scoped runtime authorization. Browser checks wait for execution history navigation before reloading and retain the real registration limiter.

The release worktree uses deterministic LangGraph inference for browser verification. The browser exercises real HTTP and PostgreSQL for sign-in, tenant permissions, agent execution, MCP discovery, registered tool calls, and document handling. An optional installed Ollama model can be selected using the worker configuration. [Model setup](MODEL_PROVIDER_SETUP.md)

### Release verification

- 118 backend tests passed, including 49 against disposable PostgreSQL databases.
- 15 isolated LangGraph worker tests and 29 Vitest tests passed.
- Python lint and formatting, Python dependency checks, wheel installation, frontend lint, TypeScript and production build were verified.
- Six Chromium scenarios passed in two groups against the production frontend. The MCP scenario verified workspace server disable and re-enable in addition to per-tool authorization.
