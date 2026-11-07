
import json
from pathlib import Path
from typing import Any

import chromadb

BASE_DIR = Path(__file__).resolve().parent
CORPUS_PATH = BASE_DIR / "data" / "mft_runbooks.json"
CHROMA_PATH = BASE_DIR / "chroma_db"

COLLECTION_NAME = "c03_mft_runbooks"
EXPECTED_DOCUMENT_COUNT = 60
TOP_K = 5

EMBEDDING_FIELDS = (
    "title",
    "protocol",
    "symptoms",
    "root_cause",
    "resolution",
)

REQUIRED_FIELDS = (
    "id",
    "group",
    "case_id",
    "protocol",
    "title",
    "symptoms",
    "root_cause",
    "resolution",
    "diagnostic_signals",
)


def load_documents(path: Path = CORPUS_PATH) -> list[dict[str, Any]]:
    """Load and validate the fixed synthetic corpus."""
    with path.open("r", encoding="utf-8") as file:
        documents = json.load(file)

    if not isinstance(documents, list):
        raise ValueError("Corpus must be a JSON array.")

    if len(documents) != EXPECTED_DOCUMENT_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_DOCUMENT_COUNT} documents, "
            f"found {len(documents)}."
        )

    seen_ids = set()

    for document in documents:
        if not isinstance(document, dict):
            raise ValueError("Each document must be a JSON object.")

        for field in REQUIRED_FIELDS:
            value = document.get(field)

            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"Document has missing or invalid field: {field}"
                )

        document_id = document["id"]

        if document_id in seen_ids:
            raise ValueError(f"Duplicate document ID: {document_id}")

        seen_ids.add(document_id)

    return documents


def build_embedding_text(document: dict[str, Any]) -> str:
    """Produce one embedding input per complete runbook."""
    return "\n".join(
        f"{field}: {document[field]}"
        for field in EMBEDDING_FIELDS
    )


def initialize_collection(documents: list[dict[str, Any]]):
    """Create the fixed index once, or reuse it on later executions."""
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))

    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        configuration={"hnsw": {"space": "cosine"}},
    )

    indexed_count = collection.count()

    if indexed_count == 0:
        collection.add(
            ids=[document["id"] for document in documents],
            documents=[
                build_embedding_text(document)
                for document in documents
            ],
            metadatas=[
                {
                    "protocol": document["protocol"],
                    "group": document["group"],
                    "case_id": document["case_id"],
                    "title": document["title"],
                }
                for document in documents
            ],
        )

    elif indexed_count != len(documents):
        raise RuntimeError(
            f"Existing collection contains {indexed_count} documents; "
            f"expected {len(documents)}. "
            "Use an empty collection for a new experiment."
        )

    return collection


def retrieve(collection, query: str, top_k: int = TOP_K) -> list[dict]:
    """Retrieve ranked runbooks using dense vector similarity."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Retrieval query must not be empty.")

    if not 1 <= top_k <= collection.count():
        raise ValueError("Invalid top_k for the indexed collection.")

    response = collection.query(
        query_texts=[query],
        n_results=top_k,
        include=["metadatas", "distances"],
    )

    ids = response["ids"][0]
    distances = response["distances"][0]
    metadatas = response["metadatas"][0]

    results = []

    for rank, (document_id, distance, metadata) in enumerate(
        zip(ids, distances, metadatas),
        start=1,
    ):
        results.append(
            {
                "rank": rank,
                "document_id": document_id,
                "cosine_distance": float(distance),
                "metadata": metadata,
            }
        )

    return results
