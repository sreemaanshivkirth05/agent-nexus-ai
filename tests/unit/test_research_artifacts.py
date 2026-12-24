from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document
from pypdf import PdfReader

from apps.gateway.research_artifacts import render
from shared.research.contracts import Evidence, Finding, Locator, ModelUsage, Report, ResearchResult


@pytest.fixture
def result():
    evidence = Evidence(
        id=uuid4(),
        organization_id=uuid4(),
        workspace_id=uuid4(),
        execution_id=uuid4(),
        invocation_id=uuid4(),
        observed_at=datetime.now(UTC),
        locator=Locator(source_type="document", source_id=uuid4(), checksum="a" * 64, page=1),
        excerpt="Invoice total: USD 13.00 <example>",
    )
    return ResearchResult(
        provider="deterministic",
        status="complete",
        usage=ModelUsage(calls=0),
        evidence=[evidence],
        report=Report(
            id=uuid4(),
            title="Synthetic research",
            report_type="invoice_discrepancy",
            objective="Review fixture",
            generated_at=datetime.now(UTC),
            executive_summary="Verified source",
            methodology="Exact quote",
            findings=[Finding(evidence_id=evidence.id, quote=evidence.excerpt)],
            limitations=["One source"],
            contradictions=[],
            recommendations=[],
        ),
    )


@pytest.mark.parametrize("format", ["md", "pdf", "docx"])
def test_report_exports_preserve_evidence_and_content(result, format):
    outcome = render(result, format, "Test workspace")
    reference = str(result.evidence[0].id)
    if format == "md":
        text = outcome.decode()
        assert "&lt;example&gt;" in text
    elif format == "pdf":
        text = " ".join(page.extract_text() for page in PdfReader(BytesIO(outcome)).pages)
    else:
        text = "\n".join(p.text for p in Document(BytesIO(outcome)).paragraphs)
    assert "Invoice total: USD 13.00" in text
    assert reference in text


def test_report_exports_require_a_validated_report(result):
    with pytest.raises(ValueError, match="validated report"):
        render(result.model_copy(update={"report": None}), "pdf", "Test workspace")
