"""Deterministic exports from the validated, persisted report."""

from html import escape
from io import BytesIO
from pathlib import Path
from typing import Literal

from docx import Document
from reportlab import __file__ as reportlab_path
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from shared.research.contracts import ResearchResult

Format = Literal["md", "pdf", "docx"]
MIMES = {
    "md": "text/markdown",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
pdfmetrics.registerFont(
    TTFont("NexusReport", str(Path(reportlab_path).parent / "fonts" / "Vera.ttf"))
)


def clean(value: str) -> str:
    return "".join(c if c in "\n\t" or ord(c) >= 32 else " " for c in value)


def lines(result: ResearchResult):
    report = result.report
    evidence = {item.id: item for item in result.evidence}
    sections = [
        ("Executive summary", [report.executive_summary]),
        ("Objective", [report.objective]),
        ("Methodology", [report.methodology]),
        ("Findings", [f"{item.quote} (Evidence {item.evidence_id})" for item in report.findings]),
        (
            "Conflicts",
            [
                f"{item.explanation} Evidence: {', '.join(map(str, item.evidence_ids))}"
                for item in report.contradictions
            ]
            or ["No conflicting labeled fields identified."],
        ),
        ("Recommendations", report.recommendations or ["No recommendations recorded."]),
        ("Limitations", report.limitations),
        (
            "Source references",
            [
                f"{item.id} | {item.locator.source_type} {item.locator.source_id} | "
                f"{
                    ', '.join(
                        f'{k}={v}'
                        for k, v in item.locator.model_dump(exclude_none=True).items()
                        if k in {'page', 'paragraph', 'sheet', 'row', 'entity', 'record'}
                    )
                    or 'preview'
                } | "
                f"SHA-256 {item.locator.checksum} | MCP invocation {item.invocation_id}"
                for item in evidence.values()
            ],
        ),
    ]
    return [(label, [clean(item) for item in entries]) for label, entries in sections]


def render(result: ResearchResult, format: Format, workspace: str) -> bytes:
    if not result.report:
        raise ValueError("A validated report is required.")
    title = clean(result.report.title)
    subtitle = clean(
        f"{workspace} | {result.report.generated_at.isoformat()} | {result.report.author}",
    )
    sections = lines(result)
    out = BytesIO()
    if format == "md":

        def literal(value):
            escaped = escape(value, quote=False)
            for char in ("\\", "[", "]", "*", "_", "\x60", "#", "!", "|"):
                escaped = escaped.replace(char, "\\" + char)
            return escaped.replace("\n", " ")

        text = [f"# {literal(title)}", literal(subtitle)]
        for heading, rows in sections:
            text.extend([f"## {heading}", *(literal(row) for row in rows)])
        out.write(("\n\n".join(text) + "\n").encode())
    elif format == "docx":
        doc = Document()
        doc.add_heading(title, 0)
        doc.add_paragraph(subtitle)
        for heading, rows in sections:
            doc.add_heading(heading, 1)
            for value in rows:
                doc.add_paragraph(value)
        doc.save(out)
    else:
        styles = getSampleStyleSheet()
        for name in ("Title", "Normal", "Heading2"):
            styles[name].fontName = "NexusReport"
        parts = [
            Paragraph(escape(title), styles["Title"]),
            Paragraph(escape(subtitle), styles["Normal"]),
        ]
        for heading, rows in sections:
            parts.append(Paragraph(escape(heading), styles["Heading2"]))
            for value in rows:
                parts.extend([Paragraph(escape(value), styles["Normal"]), Spacer(1, 6)])
        SimpleDocTemplate(out, title=title).build(parts)
    if out.tell() > 1024 * 1024:
        raise ValueError("Report exceeds its export size limit.")
    return out.getvalue()
