import asyncio
import math
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from shared.agent.contracts import (
    Capability,
    Clarification,
    ErrorInformation,
    EventPayload,
    EvidenceReference,
    ExecutionBudget,
    ExecutionPlan,
    ExecutionState,
    ModelUsage,
    NumericSummary,
    PlanStep,
    QualityReview,
    TaskRequest,
    TaskResult,
    ToolRequest,
    ToolResult,
)
from shared.mcp.contracts import ToolDefinition
from supervisor.providers import InvalidPlan, PlannerProvider, ProviderUnavailable, validate_plan

Emit = Callable[[EventPayload], Awaitable[None]]


class State(TypedDict, total=False):
    plan: dict
    ready: list[str]
    tools: list[dict]
    review: dict
    feedback: str
    model_calls: int
    input_tokens: int | None
    output_tokens: int | None
    tool_calls: int
    revisions: int
    fatal: str
    invalid: bool


def values_for(task: TaskRequest) -> list[float]:
    return (
        task.clarification.numbers
        if task.clarification and task.clarification.numbers
        else (task.task.numbers)
    )


class TaskRouter:
    async def authorized_tools(self, task: TaskRequest) -> tuple[ToolDefinition, ...]:
        return ()

    async def run(self, request: ToolRequest, task: TaskRequest) -> ToolResult:
        if request.capability == Capability.WORKSPACE_CONTEXT:
            return ToolResult(
                step_id=request.step_id,
                status="completed",
                workspace=task.workspace,
                evidence=EvidenceReference(
                    source="authorized_workspace", reference=request.step_id
                ),
            )
        if task.task.capability != Capability.NUMERIC_SUMMARY:
            raise ValueError("This task does not authorize numeric tools.")
        values = values_for(task)
        if not values:
            raise ValueError("Numeric inputs are missing.")
        total = math.fsum(values)
        return ToolResult(
            step_id=request.step_id,
            status="completed",
            numeric=NumericSummary(
                count=len(values),
                total=total,
                mean=total / len(values),
                minimum=min(values),
                maximum=max(values),
            ),
            evidence=EvidenceReference(source="submitted_numbers", reference=request.step_id),
        )


class QualityReviewer:
    def inspect(
        self, plan: ExecutionPlan, results: list[ToolResult], task: TaskRequest
    ) -> tuple[QualityReview, set[str]]:
        successful = {item.step_id: item for item in results if item.status == "completed"}
        invalid = set()
        for step in plan.steps:
            item = successful.get(step.id)
            if not item:
                continue
            if step.capability == Capability.WORKSPACE_CONTEXT:
                if (
                    item.workspace != task.workspace
                    or item.evidence is None
                    or item.evidence.source != "authorized_workspace"
                ):
                    invalid.add(step.id)
                continue
            values = values_for(task)
            summary = item.numeric
            if (
                not summary
                or not values
                or not item.evidence
                or item.evidence.source != "submitted_numbers"
            ):
                invalid.add(step.id)
                continue
            total = sum((Decimal(str(value)) for value in values), Decimal(0))
            if (
                summary.count != len(values)
                or summary.minimum != min(values)
                or summary.maximum != max(values)
                or not math.isclose(summary.total, float(total), rel_tol=1e-12, abs_tol=1e-7)
                or not math.isclose(
                    summary.mean, float(total / len(values)), rel_tol=1e-12, abs_tol=1e-7
                )
            ):
                invalid.add(step.id)
        evidence = [
            item.evidence
            for step, item in successful.items()
            if item.evidence is not None and step not in invalid
        ]
        if invalid:
            return QualityReview(
                status="revision_required",
                issues=["Output failed an independent data check."],
                revisions=["Recalculate the invalid outputs."],
                evidence=evidence,
            ), invalid
        if len(successful) < len(plan.steps) or plan.unavailable:
            return QualityReview(
                status="incomplete",
                issues=["Some planned outputs were not completed."],
                evidence=evidence,
                limitations=["Review covers supplied data and workspace metadata only."],
            ), set()
        return QualityReview(
            status="pass",
            evidence=evidence,
            limitations=["Review validates supplied data only. External claims were not assessed."],
        ), set()


class Supervisor:
    def __init__(
        self,
        provider: PlannerProvider,
        task: TaskRequest,
        budget: ExecutionBudget,
        emit: Emit,
        router: TaskRouter | None = None,
    ) -> None:
        self.provider = provider
        self.task = task
        self.budget = budget
        self.emit = emit
        self.router = router or TaskRouter()
        self.reviewer = QualityReviewer()
        self.discovered = False
        self.config = {
            "configurable": {"thread_id": str(task.execution_id)},
            "recursion_limit": budget.recursion,
        }
        self.graph = self._compile()

    async def report(self, kind: str, summary: str, step: str | None = None) -> None:
        await self.emit(EventPayload(kind=kind, summary=summary, step_id=step))

    async def plan(self, state: State) -> State:
        if not self.discovered:
            tools = await self.router.authorized_tools(self.task)
            self.task = self.task.model_copy(update={"authorized_mcp_tools": tools})
            self.discovered = True
        used = state.get("model_calls", 0)
        # Planner attempts count against the budget even for deterministic planning.
        if used >= self.budget.model_calls:
            return {"fatal": "Planner call budget exhausted."}
        try:
            plan, input_tokens, output_tokens = await self.provider.plan(
                self.task, state.get("feedback", "")
            )
        except (InvalidPlan, ValidationError):
            return {
                "invalid": True,
                "feedback": "Return a valid bounded plan.",
                "model_calls": used + 1,
            }
        except TimeoutError:
            return {"fatal": "Local model timed out.", "model_calls": used + 1}
        except ProviderUnavailable:
            return {"fatal": "Configured model provider is unavailable.", "model_calls": used + 1}
        await self.report("plan_created", "Planner returned a structured plan.")
        return {
            "plan": plan.model_dump(mode="json"),
            "invalid": False,
            "model_calls": used + 1,
            "input_tokens": self.accumulate(state, "input_tokens", input_tokens),
            "output_tokens": self.accumulate(state, "output_tokens", output_tokens),
        }

    @staticmethod
    def accumulate(state: State, key: str, count: int | None) -> int | None:
        previous = state.get(key, 0)
        return previous + count if previous is not None and count is not None else None

    async def validate(self, state: State) -> State:
        if state.get("fatal"):
            return {}
        error = state.get("feedback", "") if state.get("invalid") else ""
        if not error:
            try:
                validate_plan(
                    ExecutionPlan.model_validate(state["plan"]), self.task, self.budget.steps
                )
            except (InvalidPlan, ValidationError) as failure:
                error = (
                    str(failure)
                    if isinstance(failure, InvalidPlan)
                    else "Plan structure is invalid."
                )
        if error:
            if (
                state["model_calls"] <= self.budget.retry.max_plan_repairs
                and state["model_calls"] < self.budget.model_calls
            ):
                await self.report("retry_scheduled", "A bounded plan repair was scheduled.")
                return {"invalid": True, "feedback": error}
            return {"fatal": error, "invalid": True}
        await self.report("plan_validated", "Plan passed capability and dependency checks.")
        return {"invalid": False}

    def after_validation(self, state: State) -> str:
        if state.get("fatal"):
            return "finalize"
        if state.get("invalid"):
            return "plan"
        if ExecutionPlan.model_validate(state["plan"]).clarification:
            return "clarify"
        return "route"

    def clarify(self, state: State) -> State:
        if self.task.clarification is not None:
            return {
                "fatal": (
                    "Clarification did not resolve the task. Start a new task with complete inputs."
                )
            }
        answer = interrupt({"kind": "clarification_required"})
        try:
            self.task = self.task.model_copy(
                update={"clarification": Clarification.model_validate(answer)}
            )
        except ValidationError:
            return {"fatal": "Continuation did not contain valid clarification inputs."}
        return {"feedback": "The user supplied clarification. Plan again."}

    def route(self, state: State) -> State:
        plan = ExecutionPlan.model_validate(state["plan"])
        outcomes = {item["step_id"]: item["status"] for item in state.get("tools", [])}
        ready, blocked = [], []
        for step in plan.steps:
            if step.id in outcomes:
                continue
            statuses = [outcomes.get(dependency.step_id) for dependency in step.dependencies]
            if any(status in {"failed", "blocked", "cancelled"} for status in statuses):
                blocked.append(
                    ToolResult(step_id=step.id, status="blocked").model_dump(mode="json")
                )
            elif all(status == "completed" for status in statuses):
                ready.append(step.id)
        return {"ready": ready, "tools": state.get("tools", []) + blocked}

    async def execute(self, state: State) -> State:
        used = state.get("tool_calls", 0)
        selection = state["ready"][: min(self.budget.parallel, self.budget.tool_calls - used)]
        if not selection:
            return {"fatal": "Tool call budget exhausted.", "ready": []}
        plan = ExecutionPlan.model_validate(state["plan"])
        selected = [step for step in plan.steps if step.id in selection]
        await asyncio.gather(
            *(self.report("step_started", "Authorized tool started.", step.id) for step in selected)
        )

        async def attempt(step: PlanStep) -> ToolResult:
            try:
                result = await self.router.run(
                    ToolRequest(step_id=step.id, capability=step.capability), self.task
                )
                return ToolResult.model_validate(result)
            except (ValueError, RuntimeError):
                return ToolResult(
                    step_id=step.id,
                    status="failed",
                    error=ErrorInformation(
                        code="tool_failed", message="Local tool failed validation or execution."
                    ),
                )

        results = await asyncio.gather(*(attempt(step) for step in selected))
        for result in results:
            success = result.status == "completed"
            await self.emit(
                EventPayload(
                    kind="step_completed" if success else "step_failed",
                    summary="Tool produced a structured result."
                    if success
                    else "Tool did not complete.",
                    step_id=result.step_id,
                    mcp_server=result.mcp_server,
                    mcp_tool=result.mcp_tool,
                    mcp_transport="streamable_http" if result.mcp_server else None,
                )
            )
        return {
            "tools": state.get("tools", [])
            + [result.model_dump(mode="json") for result in results],
            "tool_calls": used + len(selection),
        }

    async def review(self, state: State) -> State:
        await self.report("review_started", "Checking the outputs against the authorized inputs.")
        plan = ExecutionPlan.model_validate(state["plan"])
        outcomes = [ToolResult.model_validate(item) for item in state.get("tools", [])]
        represented = {outcome.step_id for outcome in outcomes}
        outcomes.extend(
            ToolResult(step_id=step.id, status="blocked")
            for step in plan.steps
            if step.id not in represented
        )
        review, invalid = self.reviewer.inspect(plan, outcomes, self.task)
        if invalid:
            outcomes = [
                ToolResult(
                    step_id=item.step_id,
                    status="failed",
                    error=ErrorInformation(
                        code="review_failed",
                        message="Output failed an independent data check.",
                    ),
                )
                if item.step_id in invalid
                else item
                for item in outcomes
            ]
        await self.report("review_completed", "Independent output checks finished.")
        return {
            "review": review.model_dump(mode="json"),
            "tools": [item.model_dump(mode="json") for item in outcomes],
        }

    def revise(self, state: State) -> State:
        return {
            "tools": [item for item in state.get("tools", []) if item["status"] == "completed"],
            "revisions": state.get("revisions", 0) + 1,
        }

    def _compile(self):
        graph = StateGraph(State)
        graph.add_node("plan", self.plan)
        graph.add_node("validate_plan", self.validate)
        graph.add_node("clarify", self.clarify)
        graph.add_node("route", self.route)
        graph.add_node("execute", self.execute)
        graph.add_node("review", self.review)
        graph.add_node("revise", self.revise)
        graph.add_node("finalize", lambda _: {})
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "validate_plan")
        graph.add_conditional_edges(
            "validate_plan", self.after_validation, ["plan", "route", "clarify", "finalize"]
        )
        graph.add_conditional_edges(
            "clarify",
            lambda state: "finalize" if state.get("fatal") else "plan",
            ["plan", "finalize"],
        )
        graph.add_conditional_edges(
            "route", lambda state: "execute" if state["ready"] else "review", ["execute", "review"]
        )
        graph.add_conditional_edges(
            "execute",
            lambda state: "review" if state.get("fatal") else "route",
            ["route", "review"],
        )
        graph.add_conditional_edges(
            "review",
            lambda state: (
                "revise"
                if (
                    not state.get("fatal")
                    and state["review"]["status"] == "revision_required"
                    and state.get("revisions", 0) < self.budget.retry.max_review_cycles
                )
                else "finalize"
            ),
            ["revise", "finalize"],
        )
        graph.add_edge("revise", "route")
        graph.add_edge("finalize", END)
        return graph.compile(checkpointer=InMemorySaver())

    async def run(self) -> tuple[ExecutionState, TaskResult]:
        try:
            async with asyncio.timeout(self.budget.seconds):
                state = await self.graph.ainvoke({"tools": []}, self.config)
        except (TimeoutError, GraphRecursionError):
            saved = await self.graph.aget_state(self.config)
            state = {
                **saved.values,
                "fatal": "Execution duration or graph recursion budget exhausted.",
            }
        return self.result(state)

    def result(self, state: State, cancelled: bool = False) -> tuple[ExecutionState, TaskResult]:
        fatal = state.get("fatal")
        plan = (
            ExecutionPlan.model_validate(state["plan"])
            if state.get("plan") and not state.get("invalid")
            else None
        )
        tools = [ToolResult.model_validate(item) for item in state.get("tools", [])]
        viable = any(item.status == "completed" for item in tools)
        if cancelled:
            status = ExecutionState.CANCELLED
        elif state.get("__interrupt__"):
            status = ExecutionState.WAITING
        elif fatal or state.get("review", {}).get("status") != "pass":
            status = ExecutionState.PARTIAL if viable else ExecutionState.FAILED
        else:
            status = ExecutionState.COMPLETED
        if plan and (cancelled or fatal):
            seen = {tool.step_id for tool in tools}
            tools.extend(
                ToolResult(step_id=step.id, status="cancelled" if cancelled else "blocked")
                for step in plan.steps
                if step.id not in seen
            )
        return status, TaskResult(
            plan=plan,
            tools=tools,
            review=QualityReview.model_validate(state["review"])
            if state.get("review")
            else QualityReview(
                status="incomplete",
                issues=[fatal] if fatal else [],
            ),
            usage=ModelUsage(
                provider=self.provider.config.provider,
                model_name=self.provider.config.model_name,
                calls=state.get("model_calls", 0)
                if self.provider.config.provider == "ollama"
                else 0,
                input_tokens=state.get("input_tokens"),
                output_tokens=state.get("output_tokens"),
            ),
            limitation=fatal
            or (plan.clarification if status == ExecutionState.WAITING and plan else None),
        )
