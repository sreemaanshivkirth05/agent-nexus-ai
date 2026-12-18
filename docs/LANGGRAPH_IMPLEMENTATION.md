# How the LangGraph workflow works

**LangChain** connects the planner to ChatOllama. Its structured-output adapter asks Ollama for JSON matching the plan schema. The deterministic provider creates the same typed plans using Python. **LangGraph** decides what work happens next and keeps the data each part of the run needs.

**State** is the run's working record, including its proposed plan, tool results, review and counters. A **node** reads part of that record and can add or update fields. An **edge** connects nodes. A **conditional edge** selects the next node based on state, such as asking for clarification when inputs are missing or attempting repair after invalid planning.

```mermaid
flowchart TD
    Start([Start]) --> Plan[Plan]
    Plan --> Validate[Validate plan]
    Validate -->|Valid| Route[Route]
    Validate -->|Repair allowed| Plan
    Validate -->|Missing information| Clarify[Clarify and interrupt]
    Validate -->|Fatal| Finalize[Finalize]
    Clarify -->|Resume| Plan
    Clarify -->|Unresolved| Finalize
    Route -->|Ready steps| Execute[Execute ready steps]
    Route -->|No ready steps| Review[Review]
    Execute -->|More work| Route
    Execute -->|Budget or fatal error| Review
    Review -->|Revision allowed| Revise[Revise]
    Revise --> Route
    Review -->|Settled| Finalize
    Finalize --> Finish([End])
```

The Supervisor builds these transitions with `StateGraph`. The Planner proposes the typed plan. The Task Router selects supported steps whose dependencies are complete. The execution node uses bounded concurrent tasks for independent steps. The Quality Reviewer checks the resulting evidence and calculations before the Supervisor assembles the result. The frontend displays the submitted task's step dependencies, while the diagram above describes the fixed runtime graph.

A **checkpoint** is saved graph state associated with a run thread. The worker uses LangGraph's `InMemorySaver` within an attempt. A graph **interrupt** pauses at the clarification node. Graph tests exercise continuation with `Command(resume=...)` against that same checkpoint. In the running application, the gateway persists a validated answer and requeues the task. The worker starts a fresh attempt with that answer. If a worker exits mid-run, PostgreSQL retains the request, event history and any persisted outcome. An eligible worker can reclaim an expired lease and recompute the attempt within the remaining limits. The exact node and in-memory partial state are lost when the process exits.

Source files [State, graph and roles](../agents/supervisor-langgraph/supervisor/graph.py), [Planner and plan validation](../agents/supervisor-langgraph/supervisor/providers.py), [Graph tests](../agents/supervisor-langgraph/tests/test_graph.py). Framework references [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api), [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts), [ChatOllama](https://docs.langchain.com/oss/python/integrations/chat/ollama).
