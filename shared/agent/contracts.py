from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from shared.mcp.contracts import ToolDefinition

ShortText = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=240)
]
Objective = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=3, max_length=2000)
]
Number = Annotated[float, Field(strict=True, ge=-1e9, le=1e9, allow_inf_nan=False)]
Numbers = Annotated[list[Number], Field(max_length=64)]
StepID = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]{0,19}$")]
Provider = Literal["deterministic", "ollama", "unavailable"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1


class Capability(StrEnum):
    NUMERIC_SUMMARY = "numeric_summary"
    WORKSPACE_CONTEXT = "workspace_context"


class ExecutionState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting_for_clarification"
    CANCELLING = "cancellation_requested"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    PARTIAL = "partially_completed"
    FAILED = "failed"


ACTIVE = frozenset(
    {
        ExecutionState.QUEUED,
        ExecutionState.RUNNING,
        ExecutionState.WAITING,
        ExecutionState.CANCELLING,
    }
)


class Availability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"
    NOT_IMPLEMENTED = "not_implemented"


class AgentIdentity(Contract):
    id: Literal["supervisor", "planner", "router", "reviewer"]
    name: ShortText
    framework: Literal["langgraph"] = "langgraph"
    responsibilities: ShortText
    capabilities: tuple[Capability, ...]
    availability: Availability
    provider: Provider | None


class AgentConfiguration(Contract):
    provider: Provider
    model_name: ShortText | None = None


class RuntimeStatus(Contract):
    availability: Availability
    provider: Provider | None = None
    model_name: ShortText | None = None
    model_available: bool = False
    checked_at: AwareDatetime | None = None


class TaskSubmission(Contract):
    objective: Objective
    capability: Capability
    numbers: Numbers = Field(default_factory=list)
    idempotency_key: UUID


class Clarification(Contract):
    response: ShortText
    numbers: Numbers = Field(default_factory=list)


class Ownership(Contract):
    organization_id: UUID
    workspace_id: UUID
    actor_id: UUID


class WorkspaceSnapshot(Contract):
    id: UUID
    name: Annotated[str, StringConstraints(max_length=160, min_length=1)]
    slug: Annotated[str, StringConstraints(max_length=80, min_length=1)]


class TaskRequest(Contract):
    execution_id: UUID
    owner: Ownership
    task: TaskSubmission
    workspace: WorkspaceSnapshot
    clarification: Clarification | None = None
    authorized_mcp_tools: tuple[ToolDefinition, ...] = Field(default=(), max_length=4)


class StepDependency(Contract):
    step_id: StepID


class PlanStep(Contract):
    id: StepID
    capability: Capability
    expected_output: ShortText
    dependencies: list[StepDependency] = Field(default_factory=list, max_length=5)


class ExecutionPlan(Contract):
    objective_summary: ShortText
    assumptions: list[ShortText] = Field(default_factory=list, max_length=4)
    steps: list[PlanStep] = Field(default_factory=list, max_length=6)
    clarification: ShortText | None = None
    unavailable: list[ShortText] = Field(default_factory=list, max_length=4)
    complexity: Literal["low", "medium", "high"] = "low"


class EvidenceReference(Contract):
    source: Literal["submitted_numbers", "authorized_workspace"]
    reference: StepID


class NumericSummary(Contract):
    count: Annotated[int, Field(ge=1, le=64)]
    total: Annotated[float, Field(allow_inf_nan=False)]
    mean: Number
    minimum: Number
    maximum: Number


class ToolRequest(Contract):
    step_id: StepID
    capability: Capability


class ErrorInformation(Contract):
    code: StepID
    message: ShortText


class ToolResult(Contract):
    step_id: StepID
    status: Literal["completed", "failed", "blocked", "cancelled"]
    numeric: NumericSummary | None = None
    workspace: WorkspaceSnapshot | None = None
    evidence: EvidenceReference | None = None
    error: ErrorInformation | None = None
    mcp_server: Literal["analytics"] | None = None
    mcp_tool: Literal["calculate_numeric_summary"] | None = None
    mcp_duration_ms: Annotated[int, Field(ge=0, le=120000)] | None = None
    mcp_invocation_id: UUID | None = None


class QualityReview(Contract):
    status: Literal["pass", "revision_required", "incomplete"]
    issues: list[ShortText] = Field(default_factory=list, max_length=6)
    evidence: list[EvidenceReference] = Field(default_factory=list, max_length=6)
    revisions: list[ShortText] = Field(default_factory=list, max_length=4)
    limitations: list[ShortText] = Field(default_factory=list, max_length=4)


class ModelUsage(Contract):
    provider: Provider
    model_name: ShortText | None = None
    calls: Annotated[int, Field(ge=0, le=4)]
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None


class RetryPolicy(Contract):
    max_plan_repairs: Annotated[int, Field(ge=0, le=2)] = 1
    max_review_cycles: Annotated[int, Field(ge=0, le=1)] = 1


class ExecutionBudget(Contract):
    seconds: Annotated[int, Field(ge=1, le=110)] = 40
    steps: Annotated[int, Field(ge=1, le=6)] = 6
    model_calls: Annotated[int, Field(ge=1, le=4)] = 3
    tool_calls: Annotated[int, Field(ge=1, le=10)] = 8
    parallel: Annotated[int, Field(ge=1, le=3)] = 2
    recursion: Annotated[int, Field(ge=12, le=48)] = 32
    retry: RetryPolicy = Field(default_factory=RetryPolicy)


class TaskResult(Contract):
    plan: ExecutionPlan | None = None
    tools: list[ToolResult] = Field(default_factory=list, max_length=6)
    review: QualityReview
    usage: ModelUsage
    limitation: ShortText | None = None


class EventPayload(Contract):
    kind: Literal[
        "queued",
        "started",
        "plan_created",
        "plan_validated",
        "step_started",
        "step_completed",
        "step_failed",
        "retry_scheduled",
        "review_started",
        "review_completed",
        "clarification_required",
        "clarification_received",
        "cancellation_requested",
        "finished",
    ]
    summary: ShortText
    step_id: StepID | None = None
    mcp_server: Literal["analytics"] | None = None
    mcp_tool: Literal["calculate_numeric_summary"] | None = None
    mcp_transport: Literal["streamable_http"] | None = None


class ExecutionEvent(EventPayload):
    id: int
    occurred_at: AwareDatetime


class Cancellation(Contract):
    execution_id: UUID
    state: ExecutionState


class ExecutionView(Ownership):
    id: UUID
    objective: Objective
    state: ExecutionState
    provider: Provider
    request_id: UUID
    created_at: AwareDatetime
    updated_at: AwareDatetime
    started_at: AwareDatetime | None
    finished_at: AwareDatetime | None
    result: TaskResult | None


AGENTS = (
    ("supervisor", "Supervisor", "Coordinates graph transitions and bounded execution."),
    ("planner", "Planner", "Produces structured plans from task inputs and available tools."),
    (
        "router",
        "Task Router",
        "Checks capability, permissions, and dependencies before invoking local tools.",
    ),
    (
        "reviewer",
        "Quality Reviewer",
        "Independently checks calculations and reports incomplete evidence.",
    ),
)
