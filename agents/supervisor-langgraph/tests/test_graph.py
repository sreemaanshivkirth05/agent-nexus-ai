import asyncio
from uuid import uuid4

import pytest
from langgraph.types import Command
from pydantic import ValidationError
from supervisor.graph import Supervisor, TaskRouter
from supervisor.providers import (
    DeterministicProvider,
    InvalidPlan,
    UnavailableProvider,
    local_endpoint,
    validate_plan,
)
from supervisor.worker import load_provider

from shared.agent.contracts import (
    Capability,
    ExecutionBudget,
    ExecutionPlan,
    ExecutionState,
    NumericSummary,
    Ownership,
    PlanStep,
    StepDependency,
    TaskRequest,
)


def task(numbers=None):
    space = uuid4()
    return TaskRequest(
        execution_id=uuid4(),
        owner=Ownership(organization_id=uuid4(), workspace_id=space, actor_id=uuid4()),
        task={
            "objective": "Summarize supplied numbers",
            "capability": "numeric_summary",
            "numbers": numbers if numbers is not None else [2, 4, 9],
            "idempotency_key": uuid4(),
        },
        workspace={"id": space, "name": "Test workspace", "slug": "test"},
    )


def step(name, dependencies=(), capability=Capability.NUMERIC_SUMMARY):
    return PlanStep(
        id=name,
        capability=capability,
        expected_output="Validated tool result",
        dependencies=[StepDependency(step_id=item) for item in dependencies],
    )


class Fixed(DeterministicProvider):
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    async def plan(self, request, feedback):
        self.calls += 1
        response = self.responses[min(self.calls - 1, len(self.responses) - 1)]
        if isinstance(response, Exception):
            raise response
        return response, None, None


async def noop(_):
    return None


@pytest.mark.parametrize(
    "steps",
    [[step("a", ["b"]), step("b", ["a"])], [step("a"), step("a")], [step("a", ["missing"])], []],
)
def test_rejects_invalid_plan(steps):
    with pytest.raises(InvalidPlan):
        validate_plan(ExecutionPlan(objective_summary="Invalid plan", steps=steps), task(), 6)


def test_rejects_unknown_tool_and_untrusted_values():
    with pytest.raises(ValidationError):
        step("a", capability="arbitrary_python")
    with pytest.raises(ValidationError):
        task([float("nan")])
    with pytest.raises(ValueError):
        local_endpoint("https://example.org")
    with pytest.raises(ValueError):
        local_endpoint("http://127.0.0.1:11434/redirect")


def test_worker_model_timeout_is_explicit_and_bounded(monkeypatch):
    monkeypatch.setenv("NEXUS_AGENT_PROVIDER", "ollama")
    monkeypatch.setenv("NEXUS_OLLAMA_MODEL", "local:example")
    monkeypatch.setenv("NEXUS_OLLAMA_TIMEOUT_SECONDS", "38")
    assert load_provider().timeout.read == 38
    monkeypatch.setenv("NEXUS_OLLAMA_TIMEOUT_SECONDS", "39")
    with pytest.raises(ValueError, match="between 1 and 38"):
        load_provider()


@pytest.mark.asyncio
async def test_actual_graph_runs_two_tools_and_reviews_numbers():
    events = []

    async def emit(event):
        events.append(event)

    worker = Supervisor(DeterministicProvider(), task(), ExecutionBudget(), emit)
    assert {"plan", "validate_plan", "route", "execute", "review"} <= set(worker.graph.nodes)
    state, result = await worker.run()
    assert state == ExecutionState.COMPLETED
    assert result.review.status == "pass"
    assert result.tools[1].numeric.total == 15
    assert result.usage.calls == 0 and result.usage.input_tokens is None
    assert events[0].kind == "plan_created"
    assert events[-1].kind == "review_completed"


@pytest.mark.asyncio
async def test_parallel_dependencies_execute_only_after_success():
    plan = ExecutionPlan(
        objective_summary="Parallel work",
        steps=[
            step("first"),
            step("second"),
            step("third", ["first", "second"]),
        ],
    )
    active = set()
    completed = set()
    parallel = asyncio.Event()

    class Instrumented(TaskRouter):
        async def run(self, request, context):
            if request.step_id in {"first", "second"}:
                active.add(request.step_id)
                if len(active) == 2:
                    parallel.set()
                await asyncio.wait_for(parallel.wait(), 2)
                completed.add(request.step_id)
            else:
                assert completed == {"first", "second"}
            return await super().run(request, context)

    status, _ = await Supervisor(Fixed(plan), task(), ExecutionBudget(), noop, Instrumented()).run()
    assert status == ExecutionState.COMPLETED


@pytest.mark.asyncio
async def test_interrupt_and_resume_an_in_process_checkpoint():
    worker = Supervisor(DeterministicProvider(), task([]), ExecutionBudget(), noop)
    state, first = await worker.run()
    assert state == ExecutionState.WAITING and first.plan.clarification
    saved = await worker.graph.aget_state(worker.config)
    assert saved.next == ("clarify",)
    resumed = await worker.graph.ainvoke(
        Command(resume={"response": "These are the numbers.", "numbers": [3, 7]}),
        worker.config,
    )
    final_state, result = worker.result(resumed)
    assert final_state == ExecutionState.COMPLETED
    assert result.tools[1].numeric.total == 10


@pytest.mark.asyncio
async def test_invalid_plan_repair_is_bounded():
    provider = Fixed(InvalidPlan("malformed"))
    state, result = await Supervisor(provider, task(), ExecutionBudget(), noop).run()
    assert provider.calls == 2
    assert state == ExecutionState.FAILED
    assert result.plan is None


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", [UnavailableProvider(), Fixed(TimeoutError())])
async def test_provider_failure_ends_without_a_fake_result(provider):
    state, result = await Supervisor(provider, task(), ExecutionBudget(), noop).run()
    assert state == ExecutionState.FAILED
    assert result.tools == [] and result.limitation


@pytest.mark.asyncio
async def test_tool_budget_retains_partial_output():
    state, result = await Supervisor(
        DeterministicProvider(),
        task(),
        ExecutionBudget(tool_calls=1),
        noop,
    ).run()
    assert state == ExecutionState.PARTIAL
    assert [item.status for item in result.tools] == ["completed", "blocked"]
    assert result.limitation == "Tool call budget exhausted."


@pytest.mark.asyncio
async def test_failed_dependency_is_blocked():
    class Broken(TaskRouter):
        async def run(self, request, context):
            if request.step_id == "broken":
                raise ValueError("Private tool error")
            return await super().run(request, context)

    plan = ExecutionPlan(
        objective_summary="Test dependency",
        steps=[
            step("broken"),
            step("blocked", ["broken"]),
            step("good"),
        ],
    )
    state, result = await Supervisor(Fixed(plan), task(), ExecutionBudget(), noop, Broken()).run()
    assert state == ExecutionState.PARTIAL
    assert {item.step_id: item.status for item in result.tools} == {
        "broken": "failed",
        "blocked": "blocked",
        "good": "completed",
    }
    assert "Private tool error" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_quality_revision_does_not_accept_incorrect_calculation():
    class Wrong(TaskRouter):
        calls = 0

        async def run(self, request, context):
            actual = await super().run(request, context)
            if request.capability == Capability.NUMERIC_SUMMARY:
                self.calls += 1
                return actual.model_copy(
                    update={
                        "numeric": NumericSummary(count=3, total=500, mean=5, minimum=2, maximum=9),
                    }
                )
            return actual

    router = Wrong()
    state, result = await Supervisor(
        DeterministicProvider(), task(), ExecutionBudget(), noop, router
    ).run()
    assert router.calls == 2
    assert state == ExecutionState.PARTIAL and result.review.status == "revision_required"
    assert all(not item.numeric for item in result.tools)
