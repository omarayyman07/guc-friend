"""Text extraction and credential redaction for CMS/portal content (GUC sources)."""

from io import BytesIO

from app.guc_sources.extract import MAX_FILE_BYTES, extract_text, redact_credentials


def _docx_bytes(*paragraphs: str) -> bytes:
    import docx

    document = docx.Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Cell text Relational Algebra"
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _pptx_bytes(*slide_texts: str) -> bytes:
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    for text in slide_texts:
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
        box.text_frame.text = text
    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _pdf_bytes(text: str) -> bytes:
    # A minimal hand-written PDF with one text object (pypdf has no text writer).
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def test_max_file_bytes_is_15_mb():
    assert MAX_FILE_BYTES == 15 * 1024 * 1024


def test_extracts_docx_text():
    text = extract_text(_docx_bytes("Milestone 2 description", "Deadline November 19"), "Project.docx")
    assert "Milestone 2 description" in text
    assert "Deadline November 19" in text
    assert "Relational Algebra" in text


def test_extracts_pptx_text_from_all_slides():
    text = extract_text(_pptx_bytes("Normalization", "BCNF"), "Lecture 9.pptx")
    assert "Normalization" in text
    assert "BCNF" in text


def test_extracts_pdf_text():
    text = extract_text(_pdf_bytes("Functional Dependencies"), "Lecture 10.PDF")
    assert "Functional Dependencies" in text


def test_unknown_extension_returns_empty():
    assert extract_text(b"Rar!\x1a\x07\x00", "x.rar") == ""


def test_corrupt_file_returns_empty():
    assert extract_text(b"not a pdf", "a.pdf") == ""
    assert extract_text(b"not a docx", "a.docx") == ""
    assert extract_text(b"not a pptx", "a.pptx") == ""


def test_redacts_password_lines():
    result = redact_credentials("Mail: a@b.com\nPassword: 2020Dblab")
    assert "a@b.com" in result
    assert "Password:" in result
    assert "2020Dblab" not in result


def test_redacts_other_credential_labels():
    result = redact_credentials("pwd=hunter2 and PIN: 4455")
    assert "hunter2" not in result
    assert "4455" not in result


def test_redaction_keeps_ordinary_text():
    text = "Passwords must be hashed in Milestone 2"
    assert redact_credentials(text) == text


def test_redacts_credential_table_rows():
    result = redact_credentials("Mail | lab@example.com\nPassword | 2020Dblab")
    assert "lab@example.com" in result
    assert "2020Dblab" not in result
