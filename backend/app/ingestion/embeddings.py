from fastembed import TextEmbedding

from ..config import EMBEDDING_MODEL


class EmbeddingModel:
    def __init__(self):
        print("Loading local embedding model...")
        self.model = TextEmbedding(model_name=EMBEDDING_MODEL)
        print("Embedding model ready.")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        embeddings = self.model.embed(texts)
        return [embedding.tolist() for embedding in embeddings]

    def embed_query(self, query: str) -> list[float]:
        embedding = next(self.model.embed([query]))
        return embedding.tolist()