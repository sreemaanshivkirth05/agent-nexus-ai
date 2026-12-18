# MCP testing

Run from the project root with both disposable test database URLs configured as in [Database setup](DATABASE_SETUP.md). The PostgreSQL tests create their own temporary databases. Never point these integration tests at an existing development database.

```powershell
.\.venv\Scripts\python.exe -m pytest tests
.\.venv\Scripts\python.exe -m pytest tests/integration/test_mcp_protocol.py
$env:PYTHONPATH = "$(Get-Location);$(Get-Location)/agents/supervisor-langgraph"
$env:LANGSMITH_TRACING = 'false'
.\agents\supervisor-langgraph\.venv\Scripts\python.exe -m pytest agents/supervisor-langgraph/tests -o asyncio_default_fixture_loop_scope=function
npm.cmd --prefix apps/frontend run test
npm.cmd --prefix apps/frontend run test:e2e -- --grep 'Batch 6'
```

The protocol tests use real loopback Streamable HTTP and a real SDK-launched stdio child. Real PostgreSQL tests exercise the scoped database role, dataset policies, document authorization and stored invocation metadata. Windows tests exercise managed file integrity and actual junction rejection. The Chromium smoke runs the gateway, worker, frontend and all four actual MCP servers. Set `NEXUS_CAPTURE_MCP_SCREENSHOTS=1` for synthetic browser captures. Run test groups separately on Windows when the normal registration limiter is reached.

For outage verification, stop the Analytics process, refresh discovery, and confirm the marketplace reports unavailable while gateway health remains independent. Submit a numerical task whose workspace still allows the tool and inspect its recorded failure. Start Analytics again, rediscover and run the same task. For a local model smoke, submit a numeric task to the Ollama worker and verify provider mode, real planner token usage where returned, and the MCP evidence and result.
