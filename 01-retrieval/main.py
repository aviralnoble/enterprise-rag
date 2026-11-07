
import json
from pathlib import Path

from retrieval import (
    load_documents,
    initialize_collection,
    retrieve,
    TOP_K,
)
from evaluation import evaluate_query, export_results


BASE_DIR = Path(__file__).resolve().parent
QUERY_PATH = BASE_DIR / "data" / "test_queries.json"

EXPECTED_QUERY_COUNT = 15


def load_queries(
    path: Path = QUERY_PATH,
    valid_document_ids: set[str] | None = None,
) -> list[dict]:
    """Load and validate the predefined retrieval queries."""

    with path.open("r", encoding="utf-8") as file:
        queries = json.load(file)

    if not isinstance(queries, list):
        raise ValueError("Query fixture must be a JSON array.")

    if len(queries) != EXPECTED_QUERY_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_QUERY_COUNT} queries, "
            f"found {len(queries)}."
        )

    seen_ids = set()

    for query in queries:
        if not isinstance(query, dict):
            raise ValueError("Each query must be a JSON object.")

        query_id = query.get("id")
        query_text = query.get("query")
        expected_ids = query.get("expected_relevant_doc_ids")

        if not isinstance(query_id, str) or not query_id.strip():
            raise ValueError("Invalid query ID.")

        if query_id in seen_ids:
            raise ValueError(f"Duplicate query ID: {query_id}")

        seen_ids.add(query_id)

        if not isinstance(query_text, str) or not query_text.strip():
            raise ValueError(f"{query_id}: Query text is empty.")

        if (
            not isinstance(expected_ids, list)
            or not expected_ids
            or any(
                not isinstance(doc_id, str) or not doc_id.strip()
                for doc_id in expected_ids
            )
        ):
            raise ValueError(
                f"{query_id}: Invalid expected document IDs."
            )

        if len(expected_ids) != len(set(expected_ids)):
            raise ValueError(
                f"{query_id}: Duplicate expected document IDs."
            )

        if valid_document_ids is not None:
            unknown_ids = set(expected_ids) - valid_document_ids

            if unknown_ids:
                raise ValueError(
                    f"{query_id}: Unknown document IDs: "
                    f"{sorted(unknown_ids)}"
                )

    return queries


def run_experiment() -> None:
    """Run the complete fixed-corpus retrieval experiment."""

    print("C03 — Vector Retrieval Evaluation")
    print("-" * 40)

    # Load and validate source documents.
    documents = load_documents()
    document_ids = {doc["id"] for doc in documents}

    print(f"Documents loaded: {len(documents)}")

    # Load queries and validate relevance references.
    queries = load_queries(
        valid_document_ids=document_ids
    )

    print(f"Evaluation queries loaded: {len(queries)}")

    # Initialize the fixed Chroma collection.
    collection = initialize_collection(documents)

    print(f"Documents indexed: {collection.count()}")
    print(f"Retrieval depth: Top-{TOP_K}")
    print("-" * 40)

    all_detailed_results = []
    all_summaries = []

    # Execute all predefined retrieval tests.
    for query in queries:
        query_id = query["id"]
        query_text = query["query"]
        expected_ids = query["expected_relevant_doc_ids"]

        retrieved_results = retrieve(
            collection=collection,
            query=query_text,
            top_k=TOP_K,
        )

        detailed_results, summary = evaluate_query(
            query_id=query_id,
            expected_ids=expected_ids,
            retrieved_results=retrieved_results,
        )

        all_detailed_results.extend(detailed_results)
        all_summaries.append(summary)

        print(
            f"{query_id}: "
            f"Hit@1={summary['hit_at_1']} | "
            f"Hit@3={summary['hit_at_3']} | "
            f"Hit@5={summary['hit_at_5']} | "
            f"RR={summary['reciprocal_rank']:.3f}"
        )

    # Export evidence and calculate aggregate metrics.
    aggregate = export_results(
        detailed_results=all_detailed_results,
        summaries=all_summaries,
    )

    print("\nAggregate Retrieval Metrics")
    print("-" * 40)

    print(f"Queries evaluated: {aggregate['query_count']}")
    print(f"Hit@1: {aggregate['hit_at_1']:.3f}")
    print(f"Hit@3: {aggregate['hit_at_3']:.3f}")
    print(f"Hit@5: {aggregate['hit_at_5']:.3f}")
    print(f"MRR:   {aggregate['mrr']:.3f}")

    print("\nResults saved to:")
    print("  results/retrieval_results.csv")
    print("  results/evaluation_summary.csv")


if __name__ == "__main__":
    run_experiment()
