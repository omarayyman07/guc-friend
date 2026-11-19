"""
Text out of CMS files, and credential redaction (GUC sources).

extract_text() never raises: a file it can't read (wrong type, corrupt,
password-protected) yields "" so one bad file never fails a course or a
connect. redact_credentials() blanks the value after a credential label
-- CMS announcements really do list shared lab passwords, and GUC Friend
must never repeat one.
"""

import re
from io import BytesIO
from pathlib import PurePosixPath

MAX_FILE_BYTES = 15 * 1024 * 1024

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".pptx"}

# A credential label followed by ":", "=" or a table-cell "|" (DOCX/PPTX
# tables are extracted as "Password | value"), then the value to the end of
# the line. "Passwords must be hashed" has none of those and is left alone.
_CREDENTIAL_RE = re.compile(
    r"(?im)\b(password|passwd|passcode|pwd|pass|pin)(\s*[:=|]\s*)(\S[^\r\n]*)"
)


def redact_credentials(text: str) -> str:
    return _CREDENTIAL_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text or "")


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _docx(data: bytes) -> str:
    import docx

    document = docx.Document(BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _pptx(data: bytes) -> str:
    from pptx import Presentation

    presentation = Presentation(BytesIO(data))
    parts = []
    for slide in presentation.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


_READERS = {".pdf": _pdf, ".docx": _docx, ".pptx": _pptx}


def extension_of(filename: str) -> str:
    return PurePosixPath((filename or "").lower()).suffix


def extract_text(data: bytes, filename: str) -> str:
    reader = _READERS.get(extension_of(filename))
    if reader is None or not data:
        return ""
    try:
        text = reader(data)
    except Exception:
        return ""
    return re.sub(r"[ \t]+", " ", text).strip()
