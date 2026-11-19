"""
Read side of the public-website index (site_index.db).

The file is built on the developer's PC by `manage.py crawl-site` and
shipped with each release; the server only ever reads it (mode=ro). A
missing file just means no website evidence.
"""

import sqlite3
from pathlib import Path


class SiteIndex:

    def __init__(self, path: Path):
        self.path = Path(path)

    def chunks(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            connection = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
            connection.row_factory = sqlite3.Row
            try:
                rows = connection.execute(
                    "SELECT url, title, chunk_index, text, embedding, crawled_at FROM site_chunks ORDER BY url, chunk_index"
                ).fetchall()
            finally:
                connection.close()
        except sqlite3.Error:
            return []
        return [dict(row) for row in rows]
