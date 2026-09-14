from pathlib import Path
from typing import Any

import csv
import json

from pypdf import PdfReader
from docx import Document as DocxDocument
from openpyxl import load_workbook


SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".xlsx",
}


class DocumentLoader:
    """
    General-purpose document loader.

    Supports:
        PDF
        DOCX
        TXT
        Markdown
        CSV
        JSON
        XLSX

    The loader does not make assumptions about the subject,
    course, department, semester, or document type.
    """

    def load(self, file_path: str | Path) -> list[dict[str, Any]]:
        path = Path(file_path)

        if not path.exists():
            raise FileNotFoundError(
                f"File does not exist: {path}"
            )

        extension = path.suffix.lower()

        if extension not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type: {extension}"
            )

        if extension == ".pdf":
            return self._load_pdf(path)

        if extension == ".docx":
            return self._load_docx(path)

        if extension in {".txt", ".md"}:
            return self._load_text(path)

        if extension == ".csv":
            return self._load_csv(path)

        if extension == ".json":
            return self._load_json(path)

        if extension == ".xlsx":
            return self._load_xlsx(path)

        raise ValueError(
            f"Unsupported file type: {extension}"
        )

    def _load_pdf(self, path: Path) -> list[dict]:
        reader = PdfReader(str(path))

        pages = []

        for page_number, page in enumerate(
            reader.pages,
            start=1,
        ):
            text = page.extract_text() or ""

            text = self._clean_text(text)

            if text:
                pages.append(
                    {
                        "page": page_number,
                        "text": text,
                    }
                )

        return pages

    def _load_docx(self, path: Path) -> list[dict]:
        document = DocxDocument(str(path))

        paragraphs = []

        for paragraph in document.paragraphs:
            text = paragraph.text.strip()

            if text:
                paragraphs.append(text)

        for table in document.tables:
            for row in table.rows:
                cells = [
                    cell.text.strip()
                    for cell in row.cells
                ]

                row_text = " | ".join(
                    cell for cell in cells if cell
                )

                if row_text:
                    paragraphs.append(row_text)

        text = self._clean_text(
            "\n".join(paragraphs)
        )

        if not text:
            return []

        return [
            {
                "page": None,
                "text": text,
            }
        ]

    def _load_text(self, path: Path) -> list[dict]:
        text = path.read_text(
            encoding="utf-8",
            errors="ignore",
        )

        text = self._clean_text(text)

        if not text:
            return []

        return [
            {
                "page": None,
                "text": text,
            }
        ]

    def _load_csv(self, path: Path) -> list[dict]:
        rows = []

        with path.open(
            "r",
            encoding="utf-8",
            errors="ignore",
            newline="",
        ) as file:

            reader = csv.reader(file)

            for row in reader:
                cleaned = [
                    str(cell).strip()
                    for cell in row
                    if str(cell).strip()
                ]

                if cleaned:
                    rows.append(
                        " | ".join(cleaned)
                    )

        text = self._clean_text(
            "\n".join(rows)
        )

        if not text:
            return []

        return [
            {
                "page": None,
                "text": text,
            }
        ]

    def _load_json(self, path: Path) -> list[dict]:
        with path.open(
            "r",
            encoding="utf-8",
            errors="ignore",
        ) as file:
            data = json.load(file)

        text = json.dumps(
            data,
            indent=2,
            ensure_ascii=False,
        )

        text = self._clean_text(text)

        if not text:
            return []

        return [
            {
                "page": None,
                "text": text,
            }
        ]

    def _load_xlsx(self, path: Path) -> list[dict]:
        workbook = load_workbook(
            filename=str(path),
            data_only=True,
        )

        sheets = []

        for worksheet in workbook.worksheets:

            rows = []

            for row in worksheet.iter_rows(
                values_only=True
            ):
                values = []

                for value in row:
                    if value is not None:
                        values.append(str(value).strip())

                if values:
                    rows.append(
                        " | ".join(values)
                    )

            if rows:
                sheets.append(
                    f"Sheet: {worksheet.title}\n"
                    + "\n".join(rows)
                )

        text = self._clean_text(
            "\n\n".join(sheets)
        )

        if not text:
            return []

        return [
            {
                "page": None,
                "text": text,
            }
        ]

    @staticmethod
    def _clean_text(text: str) -> str:
        lines = []

        for line in text.splitlines():
            line = " ".join(line.split())

            if line:
                lines.append(line)

        return "\n".join(lines)