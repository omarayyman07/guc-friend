"""crawl-site: whitelist selection, page text, chunk writing and change detection. Fake fetch, no network."""

from app.guc_sources.site_crawler import SITE_SECTION_PREFIXES, crawl_site, page_text, select_urls
from app.guc_sources.site_index import SiteIndex
from tests.guc_fakes import FakeEmbedding

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://www.guc.edu.eg/en/facilities_services/transportation.aspx</loc></url>
  <url><loc>https://www.guc.edu.eg/en/home/calendar/academic_calendar.aspx?termId=30</loc></url>
  <url><loc>https://www.guc.edu.eg/en/admission/undergraduate/</loc></url>
  <url><loc>https://www.guc.edu.eg/en/home/news/news_details.aspx?newsId=1</loc></url>
  <url><loc>https://www.guc.edu.eg/en/media_gallery/photo_albums/album1.aspx</loc></url>
  <url><loc>https://www.guc.edu.eg/en/research/met/</loc></url>
  <url><loc>https://www.guc.edu.eg/en/facilities_services/transportation.aspx</loc></url>
  <url><loc>https://www.guc.edu.eg/en/facilities_services/brochure.pdf</loc></url>
</urlset>"""

PAGE = """<html><head><title>Transportation | GUC</title><style>.x{}</style></head><body>
<header><nav><a href="/">Home</a> <a href="/en/about">About</a></nav></header>
<div id="content"><h1>Transportation</h1><p>GUC buses serve many routes across Cairo and Giza.</p>
<script>var tracking = 1;</script><p>Subscriptions are reserved through the student portal.</p></div>
<footer>Copyright GUC</footer></body></html>"""


def test_prefixes_cover_student_sections():
    for prefix in ("en/home/calendar", "en/academic_programs", "en/admission", "en/facilities_services", "en/faq"):
        assert prefix in SITE_SECTION_PREFIXES


def test_select_urls_whitelist_only():
    urls = select_urls(SITEMAP)
    assert urls == [
        "https://www.guc.edu.eg/en/admission/undergraduate/",
        "https://www.guc.edu.eg/en/facilities_services/transportation.aspx",
        "https://www.guc.edu.eg/en/home/calendar/academic_calendar.aspx?termId=30",
    ]


def test_page_text_drops_navigation():
    title, text = page_text(PAGE)
    assert title == "Transportation | GUC"
    assert "GUC buses serve many routes" in text and "student portal" in text
    for noise in ("Home", "About", "Copyright", "tracking"):
        assert noise not in text


class CountingEmbedding(FakeEmbedding):
    def __init__(self):
        self.documents = 0

    def embed_documents(self, texts):
        self.documents += len(texts)
        return super().embed_documents(texts)


def fetcher(pages):
    def fetch(url):
        if url.endswith("sitemap.xml"):
            return SITEMAP
        if url not in pages:
            raise RuntimeError("404")
        return pages[url]
    return fetch


PAGES = {
    "https://www.guc.edu.eg/en/facilities_services/transportation.aspx": PAGE,
    "https://www.guc.edu.eg/en/home/calendar/academic_calendar.aspx?termId=30":
        "<html><head><title>Academic Calendar</title></head><body><p>The winter semester ends on 31 January 2027.</p></body></html>",
    "https://www.guc.edu.eg/en/admission/undergraduate/":
        "<html><head><title>Undergraduate Admission</title></head><body><p>Apply online through the admission portal.</p></body></html>",
}


def test_crawl_writes_chunks_and_hashes(tmp_path):
    out = tmp_path / "site_index.db"
    result = crawl_site(out, CountingEmbedding(), fetch=fetcher(PAGES), delay=0)
    assert result == {"pages": 3, "documents": 0, "changed": 3, "chunks": 3, "failed": 0}
    chunks = SiteIndex(out).chunks()
    assert {c["title"] for c in chunks} == {"Transportation | GUC", "Academic Calendar", "Undergraduate Admission"}
    assert any("31 January 2027" in c["text"] for c in chunks)


def test_recrawl_unchanged_page_is_not_reembedded(tmp_path):
    out = tmp_path / "site_index.db"
    crawl_site(out, CountingEmbedding(), fetch=fetcher(PAGES), delay=0)
    model = CountingEmbedding()
    changed = dict(PAGES)
    changed["https://www.guc.edu.eg/en/admission/undergraduate/"] = changed[
        "https://www.guc.edu.eg/en/admission/undergraduate/"].replace("online", "online before 1 July")
    result = crawl_site(out, model, fetch=fetcher(changed), delay=0)
    assert result["changed"] == 1 and model.documents == 1
    assert len(SiteIndex(out).chunks()) == 3


def test_failed_page_counts_and_continues(tmp_path):
    pages = {k: v for k, v in PAGES.items() if "admission" not in k}
    result = crawl_site(tmp_path / "site_index.db", CountingEmbedding(), fetch=fetcher(pages), delay=0)
    assert result["failed"] == 1 and result["pages"] == 2


def test_site_index_reads_crawler_output(tmp_path):
    out = tmp_path / "site_index.db"
    crawl_site(out, CountingEmbedding(), fetch=fetcher(PAGES), delay=0)
    row = next(c for c in SiteIndex(out).chunks() if c["title"] == "Academic Calendar")
    assert row["url"].endswith("termId=30") and row["embedding"]


def test_page_text_keeps_content_inside_aspnet_form():
    html = ("<html><head><title>Library</title></head><body><form id='aspnetForm'><nav>Menu</nav>"
            "<div><p>The library opens from 8:30 to 17:00.</p></div></form></body></html>")
    title, text = page_text(html)
    assert "The library opens from 8:30 to 17:00." in text
    assert "Menu" not in text


GUC_LAYOUT = """<html><head><title>German University in Cairo - Library</title></head><body><form>
<div class="off-canvas-wrap"><div id="top_bar_container">Home About GUC Admission Facilities</div>
<div id="main_row"><div id="second_level_menu">Library English Department</div>
<div id="main_content"><p>The library opens from 8:30 to 17:00.</p>
<a href="/docs/calender/GUC_Winter_2026_calendar.pdf">Winter 2026 Calendar</a>
<a href="/en/admission/">Admission</a><a href="https://other.site/x.pdf">elsewhere</a></div>
<div id="right_column">Featured items</div></div></div></form></body></html>"""


def test_page_text_prefers_main_content():
    title, text = page_text(GUC_LAYOUT)
    assert "The library opens from 8:30 to 17:00." in text
    for noise in ("Home About GUC", "English Department", "Featured items"):
        assert noise not in text


def test_linked_documents_only_site_docs_in_main_content():
    from app.guc_sources.site_crawler import linked_documents

    assert linked_documents(GUC_LAYOUT) == [
        ("https://www.guc.edu.eg/docs/calender/GUC_Winter_2026_calendar.pdf", "Winter 2026 Calendar"),
    ]


def test_crawl_reads_linked_documents(tmp_path, monkeypatch):
    import app.guc_sources.site_crawler as crawler

    pages = {"https://www.guc.edu.eg/en/facilities_services/transportation.aspx": GUC_LAYOUT}
    sitemap = "<urlset><url><loc>https://www.guc.edu.eg/en/facilities_services/transportation.aspx</loc></url></urlset>"

    def fetch(url):
        return sitemap if url.endswith("sitemap.xml") else pages[url]

    monkeypatch.setattr(crawler, "extract_text", lambda data, name: "Winter 2026: classes end on 7 January 2027.")
    out = tmp_path / "site_index.db"
    result = crawl_site(out, CountingEmbedding(), fetch=fetch, fetch_bytes=lambda url: b"%PDF-fake", delay=0)
    assert result["documents"] == 1
    calendar = next(c for c in SiteIndex(out).chunks() if c["url"].endswith(".pdf"))
    assert calendar["title"] == "Winter 2026 Calendar"
    assert "7 January 2027" in calendar["text"]
