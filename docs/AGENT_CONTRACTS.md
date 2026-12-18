# Agent contracts

The shared Python package uses Pydantic v2 and exports schema version 1. Gateway OpenAPI generates the frontend's TypeScript types. Extra fields are rejected, timestamps must carry timezones, identities use UUIDs, step IDs follow a bounded identifier format, and capabilities and states are enumerated. Changes to accepted payloads or wire semantics should document compatibility and versioning before introducing new worker families.

| Domain | Types |
| --- | --- |
| Identity and discovery | AgentIdentity, AgentConfiguration, RuntimeStatus, Availability and Capability |
| Input and ownership | TaskSubmission, TaskRequest, Ownership, WorkspaceSnapshot, Clarification |
| Planning and work | ExecutionPlan, PlanStep, StepDependency, ToolRequest, ToolResult, EvidenceReference |
| Outcome and runtime | ExecutionView, ExecutionState, TaskResult, ExecutionEvent, ErrorInformation, Cancellation, QualityReview, ModelUsage, ExecutionBudget and RetryPolicy |

Task objectives are bounded to 2,000 characters and numeric inputs to 64 finite numbers. Plan steps, dependencies, evidence, review issues and output collections have explicit limits. The gateway constructs ownership and workspace context from the authenticated scope. Provider usage is optional when the provider supplies no measurement. This is an internal compatibility contract. A2A will have a separately versioned protocol adapter.

See [Shared Pydantic source](../shared/agent/contracts.py) and [Frontend contracts](../apps/frontend/src/features/agents/contracts.ts).
