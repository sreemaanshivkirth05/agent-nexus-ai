import asyncio
import os
from contextlib import suppress
from uuid import UUID, uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from shared.agent.contracts import EventPayload, ExecutionBudget, ExecutionState, TaskRequest
from shared.mcp.client import MCPClient
from supervisor.graph import Supervisor
from supervisor.mcp_router import MCPRouter
from supervisor.providers import (
    DeterministicProvider,
    OllamaProvider,
    PlannerProvider,
    UnavailableProvider,
)


class LeaseLost(RuntimeError):
    pass


class Worker:
    def __init__(self, connection: psycopg.AsyncConnection, provider: PlannerProvider) -> None:
        self.connection = connection
        self.provider = provider
        self.identity = uuid4()
        self.lock = asyncio.Lock()
        self.provider_available = False
        self.mcp = MCPClient(concurrency=2, timeout=3)

    async def scalar(self, sql: str, *values):
        async with self.lock, self.connection.cursor() as cursor:
            await cursor.execute(sql, values)
            result = await cursor.fetchone()
            return result[0] if result else None

    async def heartbeat(self, *, probe: bool) -> None:
        if probe:
            self.provider_available = await self.provider.available()
        config = self.provider.config
        await self.scalar(
            "SELECT nexus_agents.heartbeat(%s,%s,%s)",
            config.provider,
            config.model_name,
            self.provider_available,
        )

    async def next(self):
        # Claim also settles expired queue entries, including in the unavailable mode.
        await self.heartbeat(probe=True)
        return await self.scalar(
            "SELECT nexus_agents.claim(%s,%s)", self.identity, self.provider.config.provider
        )

    async def execute(self, lease: dict) -> None:
        run_id = UUID(lease["id"])
        fence = (run_id, self.identity, lease["attempt"])

        async def emit(event: EventPayload) -> None:
            accepted = await self.scalar(
                "SELECT nexus_agents.event(%s,%s,%s,%s)",
                *fence,
                Jsonb(event.model_dump(mode="json")),
            )
            if not accepted:
                raise LeaseLost

        try:
            task = TaskRequest.model_validate(
                {**lease["payload"], "clarification": lease["clarification"]}
            )
            budget = ExecutionBudget(seconds=max(1, min(40, int(lease["remaining"]))))
        except (ValidationError, ValueError, TypeError):
            await self.scalar("SELECT nexus_agents.finish(%s,%s,%s,%s,%s)", *fence, "failed", None)
            return
        supervisor = Supervisor(
            self.provider,
            task,
            budget,
            emit,
            MCPRouter(self.identity, self.scalar, self.mcp),
        )
        running = asyncio.create_task(supervisor.run())
        try:
            while not running.done():
                await asyncio.wait({running}, timeout=0.75)
                if running.done():
                    break
                state = await self.scalar("SELECT nexus_agents.pulse(%s,%s,%s)", *fence)
                await self.heartbeat(probe=False)
                if state is None:
                    raise LeaseLost
                if state == ExecutionState.CANCELLING:
                    running.cancel()
                    with suppress(asyncio.CancelledError, LeaseLost):
                        await running
                    saved = await supervisor.graph.aget_state(supervisor.config)
                    status, result = supervisor.result(saved.values, cancelled=True)
                    break
            else:
                status, result = await running
            if not running.cancelled():
                status, result = await running
        except LeaseLost:
            current = await self.scalar("SELECT nexus_agents.pulse(%s,%s,%s)", *fence)
            if current == ExecutionState.CANCELLING:
                saved = await supervisor.graph.aget_state(supervisor.config)
                status, result = supervisor.result(saved.values, cancelled=True)
            else:
                return
        except (ValueError, RuntimeError, TypeError):
            saved = await supervisor.graph.aget_state(supervisor.config)
            status, result = supervisor.result(
                {**saved.values, "fatal": "The configured runtime could not finish this execution."}
            )
        finally:
            if not running.done():
                running.cancel()
                with suppress(asyncio.CancelledError):
                    await running
        await self.scalar(
            "SELECT nexus_agents.finish(%s,%s,%s,%s,%s)",
            *fence,
            status.value,
            Jsonb(result.model_dump(mode="json")),
        )


def connection_info(value: str) -> str:
    config = conninfo_to_dict(value)
    if (
        config.get("user") != "nexus_agent_worker"
        or config.get("host") not in {"127.0.0.1", "::1"}
        or not config.get("dbname")
        or not config.get("password")
        or not config.get("port")
        or set(config) - {"user", "host", "dbname", "password", "port", "sslmode"}
    ):
        raise ValueError("Configure the restricted worker PostgreSQL credentials on loopback.")
    return value


def load_provider() -> PlannerProvider:
    mode = os.getenv("NEXUS_AGENT_PROVIDER", "unavailable")
    if mode == "deterministic":
        return DeterministicProvider()
    if mode == "ollama":
        timeout = float(os.getenv("NEXUS_OLLAMA_TIMEOUT_SECONDS", "30"))
        if not 1 <= timeout <= 38:
            raise ValueError("The worker Ollama timeout must be between 1 and 38 seconds.")
        return OllamaProvider(
            os.getenv("NEXUS_OLLAMA_ENDPOINT", "http://127.0.0.1:11434"),
            os.environ["NEXUS_OLLAMA_MODEL"],
            timeout=timeout,
        )
    if mode != "unavailable":
        raise ValueError("Unknown agent provider.")
    return UnavailableProvider()


async def run_worker(once: bool = False) -> None:
    provider = load_provider()
    conninfo = connection_info(os.environ["NEXUS_AGENT_DATABASE_URL"])
    async with await psycopg.AsyncConnection.connect(
        conninfo,
        autocommit=True,
        connect_timeout=3,
        options="-c statement_timeout=4000",
    ) as connection:
        runtime = Worker(connection, provider)
        print(f"LangGraph worker started ({provider.config.provider}).", flush=True)
        while True:
            lease = await runtime.next()
            if lease is not None:
                await runtime.execute(lease)
            if once:
                return
            if lease is None:
                await asyncio.sleep(1.5)
