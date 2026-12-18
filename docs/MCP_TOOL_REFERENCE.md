# MCP tool reference

| Server | Implemented tool | Result |
| --- | --- | --- |
| Business Analytics | `calculate_numeric_summary` | Count, sum, mean, minimum and maximum for 1–64 finite numbers. |
| Business Analytics | `calculate_percentage_change` | Percentage change using the absolute value of the baseline. Zero baseline returns a tool error. |
| Business Analytics | `calculate_gross_margin` | Gross profit and gross margin percentage for amounts in one supplied currency. Zero revenue returns a tool error. |
| Business Database | `list_business_datasets` | Owned synthetic dataset catalog, paginated. |
| Business Database | `preview_dataset` | One paginated page from customers, equipment, rentals or invoices. |
| Business Database | `get_revenue_by_period` | Invoice face amounts grouped by issue month for an inclusive period of up to 366 days, in USD. |
| Business Database | `get_equipment_utilization` | Rented days divided by calendar days less maintenance days, as a percentage. |
| Business Database | `get_overdue_invoices` | Positive unpaid balances whose due date precedes the specified report date. |
| Document Processing | `list_documents` | Authorized, paginated document metadata. |
| Document Processing | `extract_document_text` | Bounded plain text, indexed by PDF pages or DOCX paragraphs when available. |
| Document Processing | `read_spreadsheet_preview` | Sheet names, selected sheet, first-row headers and bounded preview rows. |
| Workspace Files | `list_workspace_files` | Metadata and managed identifiers for workspace uploads. |
| Workspace Files | `get_file_metadata` | Metadata for one authorized managed identifier. |
| Workspace Files | `get_file_checksum` | SHA-256 verified against recorded metadata. |
| Workspace Files | `read_text_file` | Bounded TXT and CSV text by managed identifier. |

All tools are read-only. The latter three servers are classified sensitive read because they access workspace-owned data. Decimal arithmetic handles financial metrics. LangGraph routes numerical summaries to Business Analytics. Business, document and file tools are available through the authorized browser playground and views where applicable.

The registry shows the exact discovered input and output schemas. A changed fingerprint requires discovery and workspace approval again. [Implementation](../services/mcp_runtime/server.py)
