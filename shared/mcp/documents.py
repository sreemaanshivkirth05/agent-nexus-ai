"""Managed local storage and bounded plain-text extraction."""

import csv
import hashlib
import io
import os
import re
import stat
from pathlib import Path, PurePosixPath
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

from shared.mcp.contracts import MAX_UPLOAD

FORMATS = frozenset({"pdf", "docx", "txt", "csv", "xlsx"})
WINDOWS_DEVICE = re.compile(r"^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(?:\.|$)", re.I)
TEXT_CHARS = 10_000
ARCHIVE_BYTES = 12 * 1024 * 1024


class DocumentError(ValueError):
    pass


def filename_format(filename: str) -> str:
    if (
        len(filename) > 180
        or len(filename) < 5
        or filename != filename.strip(" .")
        or WINDOWS_DEVICE.match(filename)
        or re.search(r'[/\\:<>|?*"\x00-\x1f\x7f]', filename)
    ):
        raise DocumentError("Filename is invalid.")
    suffix = filename.rsplit(".", 1)[-1].lower()
    if suffix not in FORMATS:
        raise DocumentError("File format is unsupported.")
    return suffix


def check_reparse(path: Path) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise DocumentError("Managed storage link was rejected.")


class LocalStorage:
    def __init__(self, root: Path | None = None):
        self.root = (root or Path(".local/mcp-documents")).absolute()
        if self.root.anchor.startswith("\\\\") or any(part == ".." for part in self.root.parts):
            raise DocumentError("Managed storage requires a local absolute path.")

    def location(self, identifier: UUID, *, create: bool = False) -> Path:
        for directory in (*reversed(self.root.parents), self.root):
            if create and not directory.exists():
                directory.mkdir(exist_ok=True)
            check_reparse(directory)
            if not directory.is_dir():
                raise DocumentError("Managed storage directory is invalid.")
        return self.root / f"{identifier.hex}.blob"

    def put(self, identifier: UUID, data: bytes) -> None:
        path = self.location(identifier, create=True)
        with path.open("xb") as stream:
            try:
                stream.write(data)
            except OSError:
                stream.close()
                path.unlink(missing_ok=True)
                raise

    def read(self, identifier: UUID, expected: str) -> bytes:
        path = self.location(identifier)
        check_reparse(path)
        if not path.is_file():
            raise DocumentError("Managed file is not a regular file.")
        with path.open("rb") as stream:
            if os.fstat(stream.fileno()).st_nlink != 1:
                raise DocumentError("Managed file has unexpected hard links.")
            data = stream.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD or hashlib.sha256(data).hexdigest() != expected:
            raise DocumentError("Managed file integrity check failed.")
        return data

    def discard(self, identifier: UUID) -> None:
        self.location(identifier).unlink(missing_ok=True)


def environment_storage() -> LocalStorage:
    return LocalStorage(
        Path(os.environ["NEXUS_MCP_STORAGE_ROOT"])
        if "NEXUS_MCP_STORAGE_ROOT" in os.environ
        else None
    )


def check_office(data: bytes, format: str) -> None:
    required = {"[Content_Types].xml", "_rels/.rels"}
    required.add("word/document.xml" if format == "docx" else "xl/workbook.xml")
    try:
        with ZipFile(io.BytesIO(data)) as bundle:
            files = bundle.infolist()
            if (
                len(files) > 180
                or sum(item.file_size for item in files) > ARCHIVE_BYTES
                or len({x.filename.lower() for x in files}) != len(files)
                or not required <= {x.filename for x in files}
            ):
                raise DocumentError("Office archive exceeds limits or has invalid entries.")
            for item in files:
                name = item.filename
                lowered = name.lower()
                if (
                    PurePosixPath(name).is_absolute()
                    or ".." in PurePosixPath(name).parts
                    or "\\" in name
                    or ":" in name
                    or item.flag_bits & 1
                    or "vbaproject" in lowered
                    or "/embeddings/" in lowered
                    or "/externallinks/" in lowered
                    or item.file_size > max(64_000, item.compress_size * 200)
                ):
                    raise DocumentError("Office archive contains an unsupported entry.")
                if lowered.endswith((".xml", ".rels")):
                    content = bundle.read(item)
                    ElementTree.fromstring(content)
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("Office archive is malformed.") from None


def validate_upload(format: str, data: bytes) -> None:
    if format not in FORMATS or not 1 <= len(data) <= MAX_UPLOAD:
        raise DocumentError("File size or format is unsupported.")
    try:
        if format in {"txt", "csv"}:
            if "\x00" in data.decode("utf-8-sig"):
                raise DocumentError("Text contains null characters.")
            if format == "csv":
                preview(data, format, None, 1)
        elif format in {"xlsx", "docx"}:
            check_office(data, format)
            if format == "xlsx":
                workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
                workbook.close()
            else:
                Document(io.BytesIO(data))
        elif data.startswith(b"%PDF-"):
            pdf = PdfReader(io.BytesIO(data), strict=True)
            if pdf.is_encrypted:
                raise DocumentError("Password-protected PDFs are unsupported.")
            if len(pdf.pages) > 200:
                raise DocumentError("PDF page limit exceeded.")
        else:
            raise DocumentError("Invalid PDF signature.")
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("The file could not be validated.") from None


def text(data: bytes, format: str) -> tuple[dict, list[str]]:
    pages = []
    warnings = []
    try:
        if format == "pdf":
            pdf = PdfReader(io.BytesIO(data), strict=True)
            if pdf.is_encrypted:
                raise DocumentError("Password-protected PDFs are unsupported.")
            selected = pdf.pages[:12]
            remaining = TEXT_CHARS
            for index, page in enumerate(selected, 1):
                if not remaining:
                    warnings.append("Preview text was truncated.")
                    break
                source = page.get_contents()
                if source and len(source.get_data()) > ARCHIVE_BYTES:
                    warnings.append("A page exceeded extraction limits.")
                    continue
                content = page.extract_text() or ""
                pages.append({"page": index, "text": content[:remaining]})
                if len(content) > remaining:
                    warnings.append("Preview text was truncated.")
                remaining -= min(len(content), remaining)
            if len(pdf.pages) > 12:
                warnings.append("Only the first 12 pages were inspected.")
            if not any(page["text"].strip() for page in pages):
                warnings.append("No extractable text. Scanned pages require OCR.")
        elif format == "docx":
            check_office(data, format)
            document = Document(io.BytesIO(data))
            remaining = TEXT_CHARS
            for index, paragraph in enumerate(document.paragraphs[:80], 1):
                if not remaining:
                    warnings.append("Preview text was truncated.")
                    break
                value = paragraph.text[:remaining]
                pages.append({"paragraph": index, "style": paragraph.style.name, "text": value})
                remaining -= len(value)
            if len(document.paragraphs) > 80 or document.tables:
                warnings.append("Preview is limited to the first 80 body paragraphs.")
        elif format in {"txt", "csv"}:
            value = data.decode("utf-8-sig")
            pages = [{"text": value[:TEXT_CHARS]}]
            if len(value) > TEXT_CHARS:
                warnings.append("Preview text was truncated.")
        else:
            raise DocumentError("Use spreadsheet preview for this format.")
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("The file could not be extracted.") from None
    return {"sections": pages}, list(dict.fromkeys(warnings))


def preview(data: bytes, format: str, sheet: str | None, limit: int) -> tuple[dict, list[str]]:
    try:
        if format == "csv":
            if sheet is not None:
                raise DocumentError("CSV does not have named worksheets.")
            source = csv.reader(io.StringIO(data.decode("utf-8-sig")), strict=True)
            return preview_rows(source, limit, [])
        if format != "xlsx":
            raise DocumentError("The file is not a spreadsheet.")
        check_office(data, format)
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            names = workbook.sheetnames
            if not names or len(names) > 32 or (sheet is not None and sheet not in names):
                raise DocumentError("Worksheet is unavailable.")
            selected = sheet or names[0]
            result, warnings = preview_rows(
                workbook[selected].iter_rows(max_row=limit + 2, max_col=16, values_only=True),
                limit,
                names,
            )
            return {**result, "sheet": selected}, warnings
        finally:
            workbook.close()
    except DocumentError:
        raise
    except (BadZipFile, csv.Error, ValueError, OSError, KeyError):
        raise DocumentError("Spreadsheet preview failed.") from None


def preview_rows(rows, limit: int, sheets: list[str]) -> tuple[dict, list[str]]:
    collected = []
    warnings = []
    for index, row in enumerate(rows):
        if index > limit:
            if any(value not in (None, "") for value in row):
                warnings.append("Preview row limit reached.")
            break
        if len(row) > 16 or any(len(str(value)) > 120 for value in row[:16]):
            warnings.append("Columns or cell contents were truncated.")
        collected.append([None if value in (None, "") else str(value)[:120] for value in row[:16]])
    if any(None in row for row in collected):
        warnings.append("The preview includes missing values.")
    return {
        "sheets": sheets,
        "headers": collected[0] if collected else [],
        "rows": collected[1:],
    }, list(dict.fromkeys(warnings))
