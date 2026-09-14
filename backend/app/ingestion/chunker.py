import re


class DocumentChunker:
    """
    General-purpose text chunker.

    Works independently of document subject or structure.
    """

    def __init__(
        self,
        chunk_size: int = 1000,
        overlap: int = 150,
    ):
        if overlap >= chunk_size:
            raise ValueError(
                "overlap must be smaller than chunk_size"
            )

        self.chunk_size = chunk_size
        self.overlap = overlap

    def chunk(
        self,
        pages: list[dict],
    ) -> list[dict]:

        chunks = []
        global_chunk_id = 0

        for page_data in pages:

            text = page_data.get("text", "").strip()

            if not text:
                continue

            page = page_data.get("page")

            page_chunks = self._chunk_text(text)

            for chunk_text, section in page_chunks:

                chunks.append(
                    {
                        "chunk_id": global_chunk_id,
                        "page": page,
                        "text": chunk_text,
                        "section": section,
                    }
                )

                global_chunk_id += 1

        return chunks

    # Cheap, deterministic heading heuristics -- not a layout/PDF-structure
    # parser. Known rough edge (documented, not silently claimed perfect):
    # a short Title-Case line that isn't actually a heading (e.g. a name)
    # can be misdetected as one. Good enough to give chunks real
    # structural context without a new dependency.
    _ALLCAPS_HEADING_RE = re.compile(r"^[A-Z][A-Z0-9 &/\-]{2,69}$")
    _TITLECASE_HEADING_RE = re.compile(r"^([A-Z][a-zA-Z'&]*)(\s+[A-Z][a-zA-Z'&]*){0,5}$")
    _NUMBERED_HEADING_RE = re.compile(r"^(\d+(\.\d+)*[\.\)]|[IVXLC]+\.)\s+\S.{0,68}$")

    @classmethod
    def _looks_like_heading(cls, line: str) -> bool:

        line = line.strip()

        if not line or len(line) > 70:
            return False

        if cls._NUMBERED_HEADING_RE.match(line):
            return True

        if cls._ALLCAPS_HEADING_RE.match(line) and any(char.isalpha() for char in line):
            return True

        return bool(cls._TITLECASE_HEADING_RE.match(line))

    @classmethod
    def _first_heading(cls, text: str) -> str | None:

        for line in text.splitlines():

            stripped = line.strip()

            if cls._looks_like_heading(stripped):
                return stripped

        return None

    def _chunk_text(
        self,
        text: str,
    ) -> list[tuple[str, str | None]]:

        text = self._normalize(text)

        if len(text) <= self.chunk_size:
            return [(text, self._first_heading(text))]

        paragraphs = re.split(
            r"\n\s*\n",
            text,
        )

        chunks: list[tuple[str, str | None]] = []
        current = ""
        current_section: str | None = None
        active_section: str | None = None

        for paragraph in paragraphs:

            paragraph = paragraph.strip()

            if not paragraph:
                continue

            first_line = paragraph.splitlines()[0].strip()

            if self._looks_like_heading(first_line):
                active_section = first_line

            candidate = (
                f"{current}\n\n{paragraph}"
                if current
                else paragraph
            )

            if len(candidate) <= self.chunk_size:
                current = candidate
                current_section = current_section or active_section
                continue

            if current:
                chunks.append((current.strip(), current_section))

            if len(paragraph) <= self.chunk_size:
                current = paragraph
                current_section = active_section
            else:
                paragraph_chunks = self._split_long_text(
                    paragraph
                )

                chunks.extend(
                    (sub_chunk, active_section)
                    for sub_chunk in paragraph_chunks[:-1]
                )

                current = paragraph_chunks[-1]
                current_section = active_section

        if current:
            chunks.append((current.strip(), current_section))

        return chunks

    def _split_long_text(
        self,
        text: str,
    ) -> list[str]:

        chunks = []

        start = 0

        while start < len(text):

            end = min(
                start + self.chunk_size,
                len(text),
            )

            chunk = text[start:end]

            if end < len(text):

                last_space = chunk.rfind(" ")

                if last_space > self.chunk_size * 0.6:
                    end = start + last_space
                    chunk = text[start:end]

            chunk = chunk.strip()

            if chunk:
                chunks.append(chunk)

            if end >= len(text):
                break

            start = max(
                end - self.overlap,
                start + 1,
            )

        return chunks

    @staticmethod
    def _normalize(text: str) -> str:
        text = text.replace(
            "\r\n",
            "\n",
        )

        text = re.sub(
            r"[ \t]+",
            " ",
            text,
        )

        text = re.sub(
            r"\n{3,}",
            "\n\n",
            text,
        )

        return text.strip()