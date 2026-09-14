from app.ingestion.embeddings import EmbeddingModel
from app.database import VectorDatabase


def main():
    embedding_model = EmbeddingModel()
    database = VectorDatabase()

    question = "How many tutorials can I miss?"

    print(f"\nQuestion: {question}\n")

    query_embedding = embedding_model.embed_query(question)

    results = database.search(
        query_embedding=query_embedding,
        top_k=3,
    )

    print("=" * 60)

    documents = results["documents"][0]
    metadatas = results["metadatas"][0]
    distances = results["distances"][0]

    for i, (document, metadata, distance) in enumerate(
        zip(documents, metadatas, distances),
        start=1,
    ):
        print(f"\nRESULT {i}")
        print("-" * 60)
        print(f"Document: {metadata['document']}")
        print(f"Page: {metadata['page']}")
        print(f"Distance: {distance}")
        print()
        print(document)


if __name__ == "__main__":
    main()