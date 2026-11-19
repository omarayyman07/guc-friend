"""
Builds site_index.db from the public GUC website (www.guc.edu.eg).

Runs on the developer's PC (`python manage.py crawl-site`), never on the
server: from the US-hosted server one page took 18.5 s, from Egypt it's
fast, and the owner chose no extra hosting cost. The file ships with each
release and the server only reads it (app/guc_sources/site_index.py).

Only the sections that answer student questions are read; pages whose
text hasn't changed since the last run are not re-embedded.
"""

import hashlib
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import lxml.etree
import lxml.html

from ..mail.service import _chunk_text
from .extract import MAX_FILE_BYTES, SUPPORTED_EXTENSIONS, extension_of, extract_text

SITE_ROOT = "https://www.guc.edu.eg/"
SITEMAP_URL = SITE_ROOT + "sitemap.xml"

SITE_SECTION_PREFIXES: tuple[str, ...] = (
    "en/home/calendar",
    "en/academic_programs",
    "en/admission",
    "en/facilities_services",
    "en/faq",
    "en/about_guc",
    "en/contact",
)

_DROP_TAGS = ("script", "style", "noscript", "nav", "header", "footer", "iframe", "svg")  # not "form": ASP.NET wraps every page in one


def _section_path(url: str) -> str:
    return re.sub(r"/{2,}", "/", urlsplit(url).path).lstrip("/")


def select_urls(sitemap_xml: str) -> list[str]:
    locations = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", sitemap_xml or "")
    selected = set()
    for url in locations:
        path = _section_path(url)
        if not path.lower().startswith(SITE_SECTION_PREFIXES):
            continue
        if not (path.endswith("/") or path.lower().endswith(".aspx")):
            continue
        query = urlsplit(url).query
        selected.add(SITE_ROOT + path + (f"?{query}" if query else ""))
    return sorted(selected)


def _content_root(doc):
    """GUC pages put the page's own content in div#main_content; menus and side columns sit outside it."""
    for node in doc.iter("div"):
        if node.get("id") == "main_content":
            return node
    return doc.body


def page_text(html: str) -> tuple[str, str]:
    doc = lxml.html.fromstring(html)
    title_node = doc.find(".//title")
    title = " ".join((title_node.text_content() if title_node is not None else "").split())
    for tag in _DROP_TAGS:
        for node in doc.iter(tag):
            node.drop_tree()
    root = _content_root(doc)
    lines = [" ".join(line.split()) for line in root.text_content().splitlines()] if root is not None else []
    return title, "\n".join(line for line in lines if line)


def linked_documents(html: str) -> list[tuple[str, str]]:
    """PDF/DOCX/PPTX files on www.guc.edu.eg linked from a page's own content (e.g. the academic calendars)."""
    root = _content_root(lxml.html.fromstring(html))
    if root is None:
        return []
    found: dict[str, str] = {}
    for anchor in root.iter("a"):
        href = (anchor.get("href") or "").strip()
        parts = urlsplit(href)
        if parts.netloc and parts.netloc.lower() not in ("www.guc.edu.eg", "guc.edu.eg"):
            continue
        path = re.sub(r"/{2,}", "/", parts.path).lstrip("/")
        if not path or extension_of(path) not in SUPPORTED_EXTENSIONS:
            continue
        url = SITE_ROOT + path
        label = " ".join(anchor.text_content().split()) or PurePosixPath(path).stem
        found.setdefault(url, label)
    return list(found.items())


def _default_fetch(url: str) -> str:
    import requests

    response = requests.get(url, timeout=30, headers={"User-Agent": "GUC-Friend-site-indexer"})
    response.raise_for_status()
    return response.text


def _default_fetch_bytes(url: str) -> bytes | None:
    import requests

    with requests.get(url, timeout=60, stream=True, headers={"User-Agent": "GUC-Friend-site-indexer"}) as response:
        response.raise_for_status()
        chunks, size = [], 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                return None
            chunks.append(chunk)
    return b"".join(chunks)


def _open(out_path: Path) -> sqlite3.Connection:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(out_path)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS site_chunks (url TEXT NOT NULL, title TEXT NOT NULL, chunk_index INTEGER NOT NULL, "
        "text TEXT NOT NULL, embedding BLOB NOT NULL, content_hash TEXT NOT NULL, crawled_at TEXT NOT NULL)"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS idx_site_chunks_url ON site_chunks(url)")
    return connection


def _parallel(func, items, concurrency, delay):
    def run(item):
        try:
            if delay:
                time.sleep(delay)
            return item, func(item)
        except Exception:
            return item, None

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        return list(pool.map(run, items))


def crawl_site(out_path: Path, embedding_model, fetch=None, fetch_bytes=None, concurrency: int = 2,
               delay: float = 0.5) -> dict:
    import numpy as np

    fetch = fetch or _default_fetch
    fetch_bytes = fetch_bytes or _default_fetch_bytes
    urls = select_urls(fetch(SITEMAP_URL))
    result = {"pages": 0, "documents": 0, "changed": 0, "chunks": 0, "failed": 0}

    entries: list[tuple[str, str, str]] = []  # (url, title, text)
    documents: dict[str, str] = {}
    for url, html in _parallel(fetch, urls, concurrency, delay):
        try:
            if html is None:
                raise ValueError("fetch failed")
            title, text = page_text(html)
            for doc_url, label in linked_documents(html):
                documents.setdefault(doc_url, label)
        except Exception:
            result["failed"] += 1
            continue
        result["pages"] += 1
        entries.append((url, title, text))

    for doc_url, data in _parallel(fetch_bytes, sorted(documents), concurrency, delay):
        text = extract_text(data, doc_url) if data else ""
        if not text:
            result["failed"] += 1
            continue
        result["documents"] += 1
        entries.append((doc_url, documents[doc_url], text))

    connection = _open(Path(out_path))
    previous = dict(connection.execute("SELECT url, content_hash FROM site_chunks WHERE chunk_index = 0"))
    stamp = datetime.now(timezone.utc).isoformat()

    try:
        for url, title, text in entries:
            content_hash = hashlib.sha256(f"{title}\n{text}".encode("utf-8")).hexdigest()
            if previous.get(url) == content_hash:
                continue
            chunks = [f"GUC website: {title}\n{chunk}" for chunk in _chunk_text(text)]
            connection.execute("DELETE FROM site_chunks WHERE url = ?", (url,))
            if chunks:
                vectors = embedding_model.embed_documents(chunks)
                connection.executemany(
                    "INSERT INTO site_chunks VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(url, title, index, chunk, np.asarray(vector, dtype=np.float32).tobytes(), content_hash, stamp)
                     for index, (chunk, vector) in enumerate(zip(chunks, vectors))],
                )
            result["changed"] += 1

        keep = urls + sorted(documents)
        placeholders = ",".join("?" for _ in keep) or "''"
        connection.execute(f"DELETE FROM site_chunks WHERE url NOT IN ({placeholders})", keep)
        connection.commit()
        result["chunks"] = connection.execute("SELECT COUNT(*) FROM site_chunks").fetchone()[0]
    finally:
        connection.close()

    return result
