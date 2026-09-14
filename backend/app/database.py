from pathlib import Path
from datetime import datetime
import hashlib

import chromadb

from .config import VECTOR_DB_DIR


COLLECTION_NAME = "guc_knowledge"


class VectorDatabase:

    def __init__(self):

        Path(VECTOR_DB_DIR).mkdir(
            parents=True,
            exist_ok=True,
        )

        self.client = chromadb.PersistentClient(
            path=str(VECTOR_DB_DIR)
        )

        self.collection = (
            self.client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={
                    "description": (
                        "General GUC knowledge base"
                    )
                },
            )
        )

    def add_chunks(
        self,
        chunks: list[dict],
        embeddings: list[list[float]],
        document_name: str,
        file_type: str | None = None,
    ):

        if not chunks:
            return

        ids = []
        documents = []
        metadatas = []

        safe_document_name = (
            document_name
            .replace("/", "_")
            .replace("\\", "_")
        )

        for chunk, embedding in zip(
            chunks,
            embeddings,
        ):

            chunk_id = chunk["chunk_id"]

            ids.append(
                f"{safe_document_name}_{chunk_id}"
            )

            documents.append(
                chunk["text"]
            )

            metadata = {
                "document": document_name,
                "chunk_id": chunk_id,
                "source_type": "document",
            }

            page = chunk.get("page")

            if page is not None:
                metadata["page"] = page

            if file_type:
                metadata["file_type"] = file_type

            metadatas.append(metadata)

        self.collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )

    def add_manual_text(
        self,
        text: str,
        embedding: list[float],
        title: str = "Manual Knowledge",
    ):

        text = text.strip()
        title = title.strip()

        if not text:
            raise ValueError(
                "Knowledge text cannot be empty."
            )

        if not title:
            title = "Manual Knowledge"

        timestamp = datetime.now().isoformat()

        raw_id = (
            f"{title}|{timestamp}|{text}"
        )

        unique_id = hashlib.sha256(
            raw_id.encode("utf-8")
        ).hexdigest()[:24]

        document_name = (
            f"manual:{title}"
        )

        self.collection.upsert(
            ids=[
                f"manual_{unique_id}"
            ],
            documents=[
                text
            ],
            embeddings=[
                embedding
            ],
            metadatas=[
                {
                    "document": document_name,
                    "chunk_id": 0,
                    "source_type": "manual",
                    "title": title,
                }
            ],
        )

        return document_name

    def delete_document(
        self,
        document_name: str,
    ):

        self.collection.delete(
            where={
                "document": document_name
            }
        )

    def search(
        self,
        query_embedding: list[float],
        top_k: int = 10,
    ):

        count = self.collection.count()

        if count == 0:
            return {
                "documents": [[]],
                "metadatas": [[]],
                "distances": [[]],
            }

        top_k = min(
            top_k,
            count,
        )

        return self.collection.query(
            query_embeddings=[
                query_embedding
            ],
            n_results=top_k,
            include=[
                "documents",
                "metadatas",
                "distances",
            ],
        )

    def list_documents(self):

        result = self.collection.get(
            include=[
                "metadatas"
            ]
        )

        metadatas = (
            result.get(
                "metadatas",
                []
            )
            or []
        )

        documents = {}

        for metadata in metadatas:

            if not metadata:
                continue

            document_name = metadata.get(
                "document"
            )

            if not document_name:
                continue

            if document_name not in documents:

                documents[
                    document_name
                ] = {
                    "document": document_name,
                    "source_type": metadata.get(
                        "source_type",
                        "document",
                    ),
                    "file_type": metadata.get(
                        "file_type"
                    ),
                    "chunks": 0,
                }

            documents[
                document_name
            ]["chunks"] += 1

        return sorted(
            documents.values(),
            key=lambda item: item[
                "document"
            ].lower(),
        )

    def count(self) -> int:

        return self.collection.count()

    def reset(self):

        self.client.delete_collection(
            name=COLLECTION_NAME
        )

        self.collection = (
            self.client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={
                    "description": (
                        "General GUC knowledge base"
                    )
                },
            )
        )