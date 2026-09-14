from pathlib import Path
import sys

from app.database import VectorDatabase
from app.ingestion.embeddings import EmbeddingModel
from app.ingestion.loader import DocumentLoader
from app.ingestion.chunker import DocumentChunker
from app.knowledge.database import KnowledgeDatabase
from app.knowledge.identity import compute_supersession, document_id_from_filename, superseded_document_ids
from app.knowledge.metadata import extract_metadata


SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".xlsx",
}


class KnowledgeBaseIngester:

    def __init__(self):

        print("Initializing ingestion system...")

        self.loader = DocumentLoader()

        self.chunker = DocumentChunker(
            chunk_size=1000,
            overlap=150,
        )

        self.embedding_model = EmbeddingModel()
        self.database = VectorDatabase()
        self.knowledge_database = KnowledgeDatabase()

        print("Ingestion system ready.")

    def ingest_file(
        self,
        file_path: str | Path,
    ):

        path = Path(file_path)

        print()
        print("=" * 60)
        print(f"Processing: {path.name}")
        print("=" * 60)

        if not path.exists():
            print(
                f"ERROR: File does not exist: {path}"
            )
            return 0

        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            print(
                f"SKIPPED: Unsupported file type "
                f"{path.suffix}"
            )
            return 0

        try:

            pages = self.loader.load(path)

            if not pages:
                print(
                    "WARNING: No readable text found."
                )
                return 0

            print(
                f"Extracted {len(pages)} "
                f"page/section units."
            )

            chunks = self.chunker.chunk(pages)

            if not chunks:
                print(
                    "WARNING: No chunks created."
                )
                return 0

            print(
                f"Created {len(chunks)} chunks."
            )

            print("Creating embeddings...")

            texts = [
                chunk["text"]
                for chunk in chunks
            ]

            embeddings = (
                self.embedding_model
                .embed_documents(texts)
            )

            print(
                f"Created {len(embeddings)} embeddings."
            )

            document_name = path.name
            document_id = document_id_from_filename(document_name)

            # Remove the previous version of this document from both
            # stores if it already exists -- symmetric delete-then-add,
            # so the vector store and the knowledge/lexical store never
            # drift out of sync with each other.
            self.database.delete_document(
                document_name
            )
            self.knowledge_database.delete_document(
                document_id
            )

            self.database.add_chunks(
                chunks=chunks,
                embeddings=embeddings,
                document_name=document_name,
                file_type=path.suffix.lower(),
            )

            first_page_text = pages[0].get("text", "")
            metadata = extract_metadata(
                document_id=document_id,
                filename=document_name,
                text_sample=first_page_text,
            )

            self.knowledge_database.upsert_document(metadata)
            self.knowledge_database.index_chunks(document_id, chunks)

            print(
                f"Successfully indexed: "
                f"{document_name}"
            )

            if metadata.document_type:
                print(f"  Detected type: {metadata.document_type} (authority: {metadata.authority})")
            if metadata.course:
                print(f"  Detected course: {metadata.course}")

            self._update_supersession()

            return len(chunks)

        except Exception as error:

            print(
                f"ERROR processing "
                f"{path.name}: {error}"
            )

            return 0

    def ingest_directory(
        self,
        directory: str | Path,
    ):

        directory = Path(directory)

        if not directory.exists():
            raise FileNotFoundError(
                f"Directory does not exist: "
                f"{directory}"
            )

        files = [
            path
            for path in directory.rglob("*")
            if (
                path.is_file()
                and path.suffix.lower()
                in SUPPORTED_EXTENSIONS
            )
        ]

        if not files:
            print(
                "No supported documents found."
            )
            return

        print()
        print(
            f"Found {len(files)} documents."
        )

        total_chunks = 0
        successful_files = 0

        for file_path in files:

            chunks = self.ingest_file(
                file_path
            )

            if chunks > 0:
                successful_files += 1

            total_chunks += chunks

        print()
        print("=" * 60)
        print("INGESTION COMPLETE")
        print("=" * 60)

        print(
            f"Documents found: {len(files)}"
        )

        print(
            f"Documents successfully processed: "
            f"{successful_files}"
        )

        print(
            f"Total chunks indexed: "
            f"{total_chunks}"
        )

        print(
            f"Database chunks: "
            f"{self.database.count()}"
        )

    def _update_supersession(self):
        """
        Recomputes version-supersession across every document the
        knowledge registry currently knows about (not just this batch --
        a newly ingested file may supersede one from an earlier run).
        Deterministic and idempotent: reconciles every document's
        `superseded` flag against a freshly computed relationship set,
        rather than only ever adding flags, so a deleted "newer version"
        correctly un-supersedes the one that remains.
        """

        all_metadata = self.knowledge_database.list_documents()
        relationships = compute_supersession(all_metadata)
        superseded_ids = superseded_document_ids(relationships)

        for metadata in all_metadata:

            should_be_superseded = metadata.document_id in superseded_ids

            if metadata.superseded != should_be_superseded:
                self.knowledge_database.mark_superseded(metadata.document_id, should_be_superseded)

        if relationships:

            print()
            print(f"Version relationships detected: {len(superseded_ids)} document(s) superseded.")


def main():

    if len(sys.argv) < 2:

        print()
        print("Usage:")
        print(
            "python ingest_document.py "
            "<folder>"
        )
        print()

        return

    directory = sys.argv[1]

    ingester = KnowledgeBaseIngester()

    ingester.ingest_directory(
        directory
    )


if __name__ == "__main__":
    main()