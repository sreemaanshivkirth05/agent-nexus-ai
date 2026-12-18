"""First-party catalog and operator configuration."""

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from shared.mcp.contracts import Risk, ServerID

SERVERS = {
    ServerID.ANALYTICS: ("Business Analytics", "Deterministic calculations on supplied numbers."),
    ServerID.DATABASE: ("Business Database", "Workspace-owned synthetic rental records."),
    ServerID.DOCUMENT: ("Document Processing", "Bounded extraction from managed documents."),
    ServerID.FILESYSTEM: ("Workspace Files", "Read-only access by managed file identifier."),
}
TOOL_NAMES = {
    ServerID.ANALYTICS: (
        "calculate_numeric_summary",
        "calculate_percentage_change",
        "calculate_gross_margin",
    ),
    ServerID.DATABASE: (
        "list_business_datasets",
        "preview_dataset",
        "get_revenue_by_period",
        "get_equipment_utilization",
        "get_overdue_invoices",
    ),
    ServerID.DOCUMENT: (
        "list_documents",
        "extract_document_text",
        "read_spreadsheet_preview",
    ),
    ServerID.FILESYSTEM: (
        "list_workspace_files",
        "get_file_metadata",
        "get_file_checksum",
        "read_text_file",
    ),
}
PLANNED = (
    "Knowledge Retrieval",
    "Supply Chain ERP and Supplier Registry",
    "Accounts Payable",
    "Source Control",
    "Build and Test",
    "Policy and Contracts",
)


def risk(server: ServerID) -> Risk:
    return Risk.READ_ONLY if server == ServerID.ANALYTICS else Risk.SENSITIVE_READ


@dataclass(frozen=True)
class Target:
    url: str
    key: str = field(repr=False)


def validate_url(value: str) -> None:
    url = urlsplit(value)
    if (
        url.scheme != "http"
        or url.hostname != "127.0.0.1"
        or not url.port
        or url.username is not None
        or url.password is not None
        or url.path != "/mcp"
        or url.query
        or url.fragment
        or url.netloc != f"127.0.0.1:{url.port}"
    ):
        raise ValueError("Use an explicit loopback MCP HTTP endpoint.")


def target(server: ServerID, *, worker: bool = False) -> Target | None:
    prefix = f"NEXUS_MCP_{server.value.upper()}"
    key_name = f"{prefix}_WORKER_KEY" if worker else f"{prefix}_KEY"
    url, key = os.getenv(f"{prefix}_URL"), os.getenv(key_name)
    if not url or not key:
        return None
    validate_url(url)
    if len(key) < 32:
        raise ValueError("The internal MCP signing key is too short.")
    return Target(url, key)
