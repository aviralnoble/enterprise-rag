"""C04 LangChain/Chroma adapter against the existing C03 persisted collection."""

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
from langchain_chroma import Chroma
from langchain_core.embeddings import Embeddings

from native_retriever import CHROMA_PATH, COLLECTION_NAME, EXPECTED_DOCUMENTS, TOP_K


class C03Embeddings(Embeddings):
    """Reuse Chroma's default ONNX MiniLM embeddings, not FastEmbed."""

    def __init__(self):
        self._embed = DefaultEmbeddingFunction()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [
            [float(value) for value in vector]
            for vector in self._embed(input=texts)
        ]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def connect():
    """Attach to an existing collection; do not create or insert documents."""
    if not (CHROMA_PATH / "chroma.sqlite3").is_file():
        raise FileNotFoundError(f"C03 persisted Chroma database missing: {CHROMA_PATH}")
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    collection = client.get_collection(name=COLLECTION_NAME)
    if collection.count() != EXPECTED_DOCUMENTS:
        raise RuntimeError(f"Expected {EXPECTED_DOCUMENTS} documents, found {collection.count()}")
    return Chroma(
        client=client,
        collection_name=COLLECTION_NAME,
        embedding_function=C03Embeddings(),
        create_collection_if_not_exists=False,
    )


def retrieve(store: Chroma, query: str, top_k: int = TOP_K) -> list[dict]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Retrieval query must not be empty")
    count = store._collection.count()  # For C04 validation only; private API is an explicit drawback.
    if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= count:
        raise ValueError("Invalid top_k for indexed collection")
    results = store.similarity_search_with_score(query, k=top_k)
    normalized = []
    for rank, (document, distance) in enumerate(results, 1):
        if not document.id:
            raise RuntimeError("LangChain did not preserve the Chroma document ID")
        normalized.append(
            {
                "rank": rank,
                "document_id": document.id,
                "cosine_distance": float(distance),
                "metadata": document.metadata,
            }
        )
    return normalized
