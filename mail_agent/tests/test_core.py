"""Agent core: config validation, Credential Manager access, local state, attachment text extraction."""

import io

import pytest
from docx import Document
from pypdf import PdfWriter

from guc_mail_agent import credentials
from guc_mail_agent.attachments import MAX_ATTACHMENT_BYTES, extract_attachment_text
from guc_mail_agent.config import AgentConfig, ConfigError, config_path
from guc_mail_agent.state import StateStore


def _config(**overrides):
    values = {
        "server_url": "https://7wayntax4twg.ample.run",
        "mailbox_email": "student@student.guc.edu.eg",
        "username": "student@student.guc.edu.eg",
    }
    values.update(overrides)
    return AgentConfig(**values)


def test_config_rejects_http_remote():
    with pytest.raises(ConfigError):
        _config(server_url="http://example.com").validate()
    _config(server_url="http://127.0.0.1:8000").validate()
    _config(server_url="http://localhost:8000").validate()


def test_config_rejects_bad_history_and_interval():
    with pytest.raises(ConfigError):
        _config(history_days=0).validate()
    with pytest.raises(ConfigError):
        _config(interval_seconds=5).validate()


def test_config_roundtrip_and_defaults():
    config = _config()
    assert config.history_days == 180 and config.interval_seconds == 120
    config.save()
    assert AgentConfig.load() == config


def test_secrets_roundtrip_in_fake_keyring(isolated):
    credentials.set_password("student@student.guc.edu.eg", "s3cret-pw")
    credentials.set_ingest_token("gfm_token123")
    assert credentials.get_password("student@student.guc.edu.eg") == "s3cret-pw"
    assert credentials.get_ingest_token() == "gfm_token123"
    assert all(service == credentials.SERVICE_NAME for service, _ in isolated.store)


def test_config_file_contains_no_secret():
    credentials.set_password("student@student.guc.edu.eg", "s3cret-pw")
    credentials.set_ingest_token("gfm_token123")
    _config().save()
    text = config_path().read_text(encoding="utf-8")
    assert "s3cret-pw" not in text and "gfm_token123" not in text


def test_forget_removes_secrets(isolated):
    credentials.set_password("u", "pw")
    credentials.set_ingest_token("gfm_t")
    credentials.forget("u")
    assert isolated.store == {}


def test_insecure_keyring_backend_is_refused(isolated, monkeypatch):
    import keyring.backends.fail

    monkeypatch.setattr("keyring.get_keyring", lambda: keyring.backends.fail.Keyring())
    with pytest.raises(credentials.InsecureKeyringError):
        credentials.assert_secure_backend()


def test_state_persists_processed_ids(tmp_path):
    path = tmp_path / "state.db"
    state = StateStore(path)
    state.mark_processed(["a", "b"])
    state.set_needs_reconnect(True)
    reopened = StateStore(path)
    assert reopened.is_processed("a") and not reopened.is_processed("c")
    assert reopened.needs_reconnect() is True
    assert reopened.high_water_mark() is None and reopened.window_start() is None


def _pdf_bytes(text):
    from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject, NumberObject, ArrayObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    })
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _docx_bytes(text):
    document = Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_pdf_and_docx_extracted():
    assert "Arduino Uno" in extract_attachment_text("lab3.pdf", _pdf_bytes("Lab 3 needs an Arduino Uno"))
    assert "breadboard" in extract_attachment_text("Lab3.DOCX", _docx_bytes("Bring a breadboard"))


def test_corrupt_pdf_is_skipped():
    assert extract_attachment_text("broken.pdf", b"%PDF-1.4 not really a pdf") is None


def test_oversize_attachment_skipped():
    assert extract_attachment_text("big.pdf", b"x" * (MAX_ATTACHMENT_BYTES + 1)) is None


def test_unsupported_type_skipped():
    assert extract_attachment_text("photo.jpg", b"\xff\xd8\xff") is None
    assert extract_attachment_text("old.doc", b"\xd0\xcf\x11\xe0") is None
