"""The app page (index.html) must be re-checked by browsers, or students keep an old version after a deploy."""

from fastapi.testclient import TestClient

import app.main as main_module


def test_index_page_is_served_with_no_cache(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>GUC Friend</title>", encoding="utf-8")
    monkeypatch.setattr(main_module, "SERVE_FRONTEND", True)
    monkeypatch.setattr(main_module, "FRONTEND_DIST", tmp_path)
    response = TestClient(main_module.app).get("/")
    assert response.status_code == 200
    assert "GUC Friend" in response.text
    assert response.headers["cache-control"] == "no-cache"
