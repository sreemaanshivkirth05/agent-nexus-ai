# Model providers

| Provider | Behavior |
| --- | --- |
| deterministic | Explicit test mode. Real LangGraph nodes and local tools run with a reproducible Python-generated plan. Model token usage is absent. |
| ollama | Uses LangChain ChatOllama with JSON-schema structured output and separately validated plans. Availability requires an installed local tag with completion support. Health reports availability and the selected model, while inference has its own timeout and validation. |
| unavailable | Default worker mode. The gateway remains independently available and rejects new agent submissions with the typed unavailable response. |

Inspect the installed tags and select a local completion model. Start the worker with the restricted database URL from [Runtime setup](AGENT_RUNTIME_SETUP.md).

```powershell
ollama list
$env:NEXUS_AGENT_PROVIDER = 'ollama'
$env:NEXUS_OLLAMA_ENDPOINT = 'http://127.0.0.1:11434'
$env:NEXUS_OLLAMA_MODEL = 'qwen3.5:4b'
.\scripts\Start-NexusAgentWorker.ps1
```

The adapter has bounded connection and generation time, a 4,096-token context and a 768-token generation cap. Invalid plans can trigger a bounded repair. Actual provider token usage appears when supplied. There is no cloud fallback. Do not select remote tags or download a new model for routine verification. See the dated [development log](DEVELOPMENT_LOG.md) for the local inference result from this machine.
