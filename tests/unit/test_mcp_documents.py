import hashlib
import io
import os
import subprocess
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from shared.mcp.documents import (
    DocumentError,
    LocalStorage,
    filename_format,
    preview,
    text,
    validate_upload,
)


@pytest.mark.parametrize(
    "name",
    [
        "../private.txt",
        "C:/Windows/file.txt",
        r"\\remote\share\file.txt",
        r"\\?\C:\secret.txt",
        "notes.txt:stream",
        "NUL.txt",
        "com1.csv",
        "bad.exe",
    ],
)
def test_rejects_untrusted_windows_names(name):
    with pytest.raises(DocumentError):
        filename_format(name)


def test_valid_docx_and_xlsx_and_csv():
    stream = io.BytesIO()
    document = Document()
    document.add_paragraph("Synthetic equipment report")
    document.save(stream)
    payload = stream.getvalue()
    validate_upload("docx", payload)
    assert text(payload, "docx")[0]["sections"][0]["text"] == "Synthetic equipment report"
    stream = io.BytesIO()
    book = Workbook()
    book.active.title = "Equipment"
    book.active.append(["Asset", "Count"])
    book.active.append(["Lift", 12])
    book.save(stream)
    payload = stream.getvalue()
    validate_upload("xlsx", payload)
    sheet, _ = preview(payload, "xlsx", "Equipment", 2)
    assert sheet["sheets"] == ["Equipment"]
    assert sheet["rows"][0][:2] == ["Lift", "12"]
    validate_upload("csv", b"asset,count\nlift,12")
    assert preview(b"asset,count\nlift,12", "csv", None, 1)[0]["rows"] == [["lift", "12"]]


def test_pdf_text_and_corrupt_or_bomb_archive():
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 12 30 Td (Synthetic lift) Tj ET")
    page[NameObject("/Contents")] = stream
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {
                    NameObject("/F1"): DictionaryObject(
                        {
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject("/Helvetica"),
                        }
                    ),
                }
            )
        }
    )
    mem = io.BytesIO()
    writer.write(mem)
    validate_upload("pdf", mem.getvalue())
    assert "Synthetic lift" in text(mem.getvalue(), "pdf")[0]["sections"][0]["text"]
    with pytest.raises(DocumentError):
        validate_upload("pdf", b"%PDF- invalid")
    mem = io.BytesIO()
    with ZipFile(mem, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("_rels/.rels", "<Relationships/>")
        archive.writestr("xl/workbook.xml", "<root>" + " " * (13 * 1024 * 1024) + "</root>")
    with pytest.raises(DocumentError):
        validate_upload("xlsx", mem.getvalue())


def test_managed_uuid_storage_detects_tampering(tmp_path):
    store = LocalStorage(tmp_path / "managed")
    identifier = uuid4()
    store.put(identifier, b"synthetic")
    assert store.read(identifier, hashlib.sha256(b"synthetic").hexdigest()) == b"synthetic"
    with pytest.raises(DocumentError):
        store.read(identifier, hashlib.sha256(b"modified").hexdigest())
    with pytest.raises(FileExistsError):
        store.put(identifier, b"second version")


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows junction support")
def test_windows_junction_escape(tmp_path):
    storage = LocalStorage(tmp_path / "storage")
    identifier = uuid4()
    outside = tmp_path / "unmanaged"
    outside.mkdir()
    link = storage.root
    command = subprocess.run(
        ["cmd.exe", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True, check=False
    )
    assert command.returncode == 0
    try:
        assert os.path.isjunction(link)
        with pytest.raises(DocumentError, match="link was rejected"):
            storage.put(identifier, b"protected")
        assert list(outside.iterdir()) == []
    finally:
        link.rmdir()
