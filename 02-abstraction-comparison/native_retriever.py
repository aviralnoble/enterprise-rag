"""C04 direct-Chroma retrieval against the existing C03 persisted collection."""
from pathlib import Path

import chromadb

C03_DIR = Path(__file__).resolve().parent.parent / "01-retrieval"
CHROMA_PATH = C03_DIR / "chroma_db"
COLLECTION_NAME = "c03_mft_runbooks"
EXPECTED_DOCUMENTS = 60
TOP_K = 5


def connect():
    """Open an existing collection; never create or ingest documents."""
    if not (CHROMA_PATH / "chroma.sqlite3").is_file():
        raise FileNotFoundError(f"C03 persisted Chroma database missing: {CHROMA_PATH}")
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    collection = client.get_collection(name=COLLECTION_NAME)
    if collection.count() != EXPECTED_DOCUMENTS:
        raise RuntimeError(f"Expected {EXPECTED_DOCUMENTS} documents, found {collection.count()}")
    return collection


def retrieve(collection, query: str, top_k: int = TOP_K) -> list[dict]:
    """Match the existing C03 native query path and result contract."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Retrieval query must not be empty")
    if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= collection.count():
        raise ValueError("Invalid top_k for indexed collection")
    response = collection.query(
        query_texts=[query], n_results=top_k, include=["metadatas", "distances"]
    )
    return [
        {
            "rank": rank,
            "document_id": doc_id,
            "cosine_distance": float(distance),
            "metadata": metadata,
        }
        for rank, (doc_id, distance, metadata) in enumerate(
            zip(response["ids"][0], response["distances"][0], response["metadatas"][0]), 1
        )
    ]
