"""
Attachment text extraction: PDF and Word (.docx) only, in memory.

Attachment bytes are never written to disk and never executed; only the
extracted text is uploaded. Anything else -- images, legacy .doc,
archives, corrupt or encrypted files, files over the size cap -- is
skipped (returns None).
"""

import io
import logging

MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
MAX_ATTACHMENT_CHARS = 100_000

logger = logging.getLogger("guc_mail_agent.attachments")


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))

    if reader.is_encrypted:
        # Only an empty user password is tried; a protected file is skipped.
        if not reader.decrypt(""):
            raise ValueError("encrypted pdf")

    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _docx_text(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]

    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))

    return "\n".join(parts)


_EXTRACTORS = {".pdf": _pdf_text, ".docx": _docx_text}


def extract_attachment_text(filename: str, data: bytes) -> str | None:

    suffix = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    extractor = _EXTRACTORS.get(suffix)

    if extractor is None or not data or len(data) > MAX_ATTACHMENT_BYTES:
        return None

    try:
        text = extractor(data).strip()
    except Exception as error:
        logger.warning("attachment_skipped type=%s error_class=%s", suffix, type(error).__name__)
        return None

    return text[:MAX_ATTACHMENT_CHARS] or None
