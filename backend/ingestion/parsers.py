from __future__ import annotations

import io
from typing import Tuple

from pypdf import PdfReader
try:
    # Optional, used if PyPDF returns empty
    from pdfminer.high_level import extract_text as pdfminer_extract_text
except Exception:
    pdfminer_extract_text = None  # type: ignore
import docx


def read_txt(file_bytes: bytes, encoding: str = "utf-8") -> str:
    return file_bytes.decode(encoding, errors="ignore")


def read_pdf(file_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(file_bytes))
    texts = []
    for page in reader.pages:
        texts.append(page.extract_text() or "")
    text = "\n".join(texts)
    if text.strip():
        return text
    # Fallback 1: pdfminer.six direct extraction (text-based PDFs)
    if pdfminer_extract_text is not None:
        try:
            pm_text = pdfminer_extract_text(io.BytesIO(file_bytes)) or ""
            if pm_text.strip():
                return pm_text
        except Exception:
            pass
    # Fallback 2: unstructured, with OCR if available
    try:
        from unstructured.partition.pdf import partition_pdf
        # Try auto/hi_res strategy first
        elements = partition_pdf(file=io.BytesIO(file_bytes), strategy="auto")
        utext = "\n".join([e.text for e in elements if getattr(e, "text", "").strip()])
        if utext.strip():
            return utext
        # Try OCR-only if still empty
        elements = partition_pdf(file=io.BytesIO(file_bytes), strategy="ocr_only")
        utext = "\n".join([e.text for e in elements if getattr(e, "text", "").strip()])
        return utext
    except Exception:
        return text


def _docx_iter_table_text(document: "docx.document.Document") -> str:
    parts = []
    try:
        for table in document.tables:
            for row in table.rows:
                for cell in row.cells:
                    # Each cell may contain paragraphs
                    for p in cell.paragraphs:
                        if p.text:
                            parts.append(p.text)
    except Exception:
        pass
    return "\n".join(parts)


def read_docx(file_bytes: bytes) -> str:
    buf = io.BytesIO(file_bytes)
    document = docx.Document(buf)
    # Paragraphs
    paras = "\n".join(p.text for p in document.paragraphs if p.text)
    # Tables
    tables = _docx_iter_table_text(document)
    # Headers/Footers per section
    hf_parts = []
    try:
        for section in document.sections:
            header = getattr(section, "header", None)
            if header:
                for p in header.paragraphs:
                    if p.text:
                        hf_parts.append(p.text)
            footer = getattr(section, "footer", None)
            if footer:
                for p in footer.paragraphs:
                    if p.text:
                        hf_parts.append(p.text)
    except Exception:
        pass
    hf_text = "\n".join(hf_parts)

    text = "\n".join([t for t in [paras, tables, hf_text] if t])
    if text.strip():
        return text
    # Fallback: unstructured, if available
    try:
        from unstructured.partition.docx import partition_docx
        buf2 = io.BytesIO(file_bytes)
        elements = partition_docx(file=buf2)
        utext = "\n".join([e.text for e in elements if getattr(e, "text", "").strip()])
        return utext
    except Exception:
        return text


def parse_any(file_bytes: bytes, content_type: str, filename: str | None = None) -> Tuple[str, str]:
    """
    Returns (text, detected_type) where detected_type is one of: 'txt', 'pdf', 'docx'.
    """
    ct = (content_type or "").lower()
    fn = (filename or "").lower()
    if ct.endswith("/pdf") or fn.endswith(".pdf"):
        return read_pdf(file_bytes), "pdf"
    if "word" in ct or fn.endswith(".docx") or fn.endswith(".doc"):
        return read_docx(file_bytes), "docx"
    return read_txt(file_bytes), "txt"


