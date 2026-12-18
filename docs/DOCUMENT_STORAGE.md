# Workspace document storage

Authenticated users with invocation permission can upload PDF, DOCX, UTF-8 TXT, CSV and XLSX up to 4 MiB. Each workspace can hold up to 25 documents. The gateway validates the upload, stores it under a generated UUID, and records scoped metadata and SHA-256 in PostgreSQL. Failed database writes trigger file cleanup. Authorized readers can fetch metadata through the gateway. Preview requires the respective enabled Document MCP tool.

The default root is `.local/mcp-documents` outside the frontend. Set `NEXUS_MCP_STORAGE_ROOT` consistently on the gateway, document service and filesystem service. Each read checks the managed file's integrity and rejects observed links and reparse points. The original filename is display metadata only. Office processing checks archive paths and sizes, parses XML defensively, and rejects macro, embedded and external workbook payloads. PDF extraction uses BSD-3-Clause pypdf. Openpyxl reads stored spreadsheet cell values and does not calculate formulas. Results display as escaped text.

Preview limits include 12 PDF pages, 80 DOCX body paragraphs, 10,000 text characters and up to 25 spreadsheet rows and 16 columns. Blank or scanned PDFs can report no extractable text, and encrypted PDFs are rejected at upload. DOCX tables and complete Office layout are outside the bounded preview. OCR, RAG, automatic retention, external downloads and document deletion remain planned. Storage currently uses a local filesystem interface whose implementation can be replaced with an authorized object store.

See [storage and parser source](../shared/mcp/documents.py), [gateway upload](../apps/gateway/mcp.py), and [security boundaries](MCP_SECURITY.md).
