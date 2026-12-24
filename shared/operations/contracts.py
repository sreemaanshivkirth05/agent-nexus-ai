"""Stable transport for synthetic operations and human decisions."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=240)
]
Action = Literal["maintenance_review", "invoice_followup", "utilization_review"]
State = Literal[
    "pending",
    "awaiting_approval",
    "approved",
    "rejected",
    "revision_requested",
    "expired",
    "cancelled",
    "invalidated",
    "denied",
    "failed",
    "completed",
]
Provider = Literal["deterministic", "ollama", "unavailable"]
Decision = Literal["approve", "reject", "request_revision"]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
ACTIONS = ("maintenance_review", "invoice_followup", "utilization_review")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1


class OperationsRequest(Contract):
    action: Action
    analytics_execution_id: UUID
    research_execution_id: UUID | None = None


class PolicyDefinition(Contract):
    allowed: Annotated[list[Action], Field(min_length=1, max_length=3)]
    denied: Annotated[list[Action], Field(max_length=3)] = Field(default_factory=list)
    reviewer_role: Literal["owner", "admin"] = "admin"
    approvals: Annotated[int, Field(strict=True, ge=1, le=3)] = 1
    ttl_minutes: Annotated[int, Field(strict=True, ge=1, le=8)] = 6
    require_research: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def unique_actions(self):
        if len(self.allowed) != len(set(self.allowed)) or len(self.denied) != len(set(self.denied)):
            raise ValueError("Policy action lists require unique entries.")
        return self


class Policy(Contract):
    id: UUID
    definition: PolicyDefinition
    active: bool
    retired: bool
    created_at: AwareDatetime


class PolicyDecision(Contract):
    allowed: bool
    reason: Literal[
        "missing_policy", "denied_action", "missing_research", "human_approval_required"
    ]


def evaluate_policy(
    definition: PolicyDefinition | None, action: Action, has_research: bool
) -> PolicyDecision:
    if definition is None:
        return PolicyDecision(allowed=False, reason="missing_policy")
    if action not in definition.allowed or action in definition.denied:
        return PolicyDecision(allowed=False, reason="denied_action")
    if definition.require_research and not has_research:
        return PolicyDecision(allowed=False, reason="missing_research")
    return PolicyDecision(allowed=True, reason="human_approval_required")


class HumanDecision(Contract):
    decision: Decision
    fingerprint: Digest
    policy_id: UUID


class RecordedDecision(Contract):
    user_id: UUID
    decision: Decision
    created_at: AwareDatetime


class OperationsSummary(Contract):
    state: State
    receipt_id: UUID | None = None


class OperationsRuntime(Contract):
    availability: Literal["available", "unavailable", "disabled", "not_configured", "stale"]
    provider: Provider | None = None
    model: Text | None = None
    observed_at: AwareDatetime | None = None


class AgentAdvice(Contract):
    recommendation: Text
    limitation: Text


class OperationsUsage(Contract):
    provider: Provider
    model: Text | None = None
    calls: Annotated[int, Field(ge=0, le=8)]
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None


class Plan(Contract):
    steps: Annotated[list[AgentAdvice], Field(min_length=3, max_length=3)]
    usage: OperationsUsage


class Receipt(Contract):
    id: UUID
    fingerprint: Digest
    action: Action
    record_id: UUID
    executed_at: AwareDatetime


class OperationView(Contract):
    execution_id: UUID
    playground: bool = False
    requester_id: UUID
    objective: str
    workspace_id: UUID
    action: Action
    analytics_execution_id: UUID
    research_execution_id: UUID | None = None
    state: State
    policy_id: UUID | None = None
    fingerprint: Digest | None = None
    expires_at: AwareDatetime | None = None
    enterprise_approval_pending: bool = False
    plan: Plan | None = None
    compliance: PolicyDecision | None = None
    decisions: list[RecordedDecision] = Field(default_factory=list)
    receipt: Receipt | None = None
    execution_usage: OperationsUsage | None = None
    created_at: AwareDatetime
    risk: Literal["low", "review"]


PROFILES = (
    ("Operations Agent", "Prepares recommendations from approved, verified source references."),
    ("Compliance Agent", "Explains deterministic synthetic action policy decisions."),
    ("Approval Agent", "Packages the recommendation for an eligible human reviewer."),
    ("Execution Agent", "Runs the approved synthetic action through a fenced handler."),
)
