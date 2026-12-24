"""Tenant-aware research contracts shared by the gateway and worker runtimes."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from shared.mcp.contracts import Contract, HexDigest, ShortText

Excerpt = Annotated[
    str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=360)
]
ReportType = Literal[
    "business_research",
    "document_analysis",
    "supplier_assessment",
    "invoice_discrepancy",
    "management_briefing",
]
Provider = Literal["deterministic", "ollama", "unavailable"]


class ResearchRequest(Contract):
    report_type: ReportType
    knowledge_collection: UUID | None = None
    documents: list[UUID] = Field(default_factory=list, max_length=2)
    datasets: list[UUID] = Field(default_factory=list, max_length=1)

    @model_validator(mode="after")
    def check_selection(self):
        if len(set(self.documents)) != len(self.documents) or not (
            self.documents or self.datasets or self.knowledge_collection
        ):
            raise ValueError("Select one or more distinct workspace sources.")
        if self.report_type == "document_analysis" and not (
            self.documents or self.knowledge_collection
        ):
            raise ValueError("Select a document for document analysis.")
        return self


class Locator(Contract):
    source_type: Literal["document", "dataset", "analytics"]
    source_id: UUID
    checksum: HexDigest
    chunk_id: UUID | None = None
    revision: int | None = None
    page: Annotated[int, Field(ge=1, le=200)] | None = None
    paragraph: Annotated[int, Field(ge=1, le=80)] | None = None
    sheet: Annotated[str, StringConstraints(max_length=31)] | None = None
    row: Annotated[int, Field(ge=1, le=26)] | None = None
    entity: Literal["invoices"] | None = None
    record: int | None = None


class Evidence(Contract):
    id: UUID
    organization_id: UUID
    workspace_id: UUID
    execution_id: UUID
    invocation_id: UUID
    observed_at: AwareDatetime
    locator: Locator
    excerpt: Excerpt


class Claim(Contract):
    evidence_id: UUID
    quote: Excerpt


class Finding(Contract):
    evidence_id: UUID
    quote: Excerpt
    kind: Literal["verified_excerpt"] = "verified_excerpt"


class Conflict(Contract):
    kind: Literal["amount", "date", "supplier"]
    evidence_ids: list[UUID] = Field(min_length=2, max_length=3)
    explanation: ShortText


class ReportDraft(Contract):
    title: ShortText
    claims: list[Claim] = Field(max_length=8)
    recommendations: list[ShortText] = Field(max_length=3)


class ModelUsage(Contract):
    calls: int = Field(ge=0, le=10)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


class Report(Contract):
    id: UUID
    title: ShortText
    report_type: ReportType
    objective: Annotated[str, StringConstraints(min_length=3, max_length=2000)]
    generated_at: AwareDatetime
    author: Literal["Report Writer"] = "Report Writer"
    executive_summary: ShortText
    methodology: ShortText
    findings: list[Finding] = Field(max_length=8)
    contradictions: list[Conflict] = Field(max_length=8)
    recommendations: list[ShortText] = Field(max_length=3)
    limitations: list[ShortText] = Field(max_length=8)


class ResearchResult(Contract):
    report: Report | None = None
    evidence: list[Evidence] = Field(max_length=18)
    provider: Provider
    usage: ModelUsage
    status: Literal["complete", "partial", "failed"]
    limitation: ShortText | None = None


class ResearchSummary(Contract):
    status: Literal["complete", "partial", "failed"]
    evidence_count: int = Field(ge=0, le=18)
    report_id: UUID | None = None
    limitation: ShortText | None = None


class Runtime(Contract):
    availability: Literal["available", "unavailable", "not_configured", "stale"]
    provider: Provider | None = None
    model_name: ShortText | None = None
    observed_at: AwareDatetime | None = None


class AgentProfile(Contract):
    name: ShortText
    framework: Literal["OpenAI Agents SDK"] = "OpenAI Agents SDK"
    responsibilities: ShortText
    capabilities: tuple[ShortText, ...]
    runtime: Runtime


class ReportRow(Contract):
    execution_id: UUID
    report_id: UUID | None = None
    objective: ShortText | Annotated[str, StringConstraints(max_length=2000)]
    state: ShortText
    created_at: AwareDatetime
    report_type: ReportType
    title: ShortText | None = None
