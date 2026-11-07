
import csv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RESULTS_DIR = BASE_DIR / "results"

RETRIEVAL_RESULTS_PATH = RESULTS_DIR / "retrieval_results.csv"
EVALUATION_SUMMARY_PATH = RESULTS_DIR / "evaluation_summary.csv"


def evaluate_query(
    query_id: str,
    expected_ids: list[str],
    retrieved_results: list[dict],
) -> tuple[list[dict], dict]:
    """
    Evaluate one query against its predefined relevant document IDs.

    A query succeeds at k if at least one relevant document
    appears within the first k results.
    """
    if not expected_ids:
        raise ValueError(f"{query_id}: Expected IDs cannot be empty.")

    expected_set = set(expected_ids)
    detailed_results = []
    first_relevant_rank = None

    for position, result in enumerate(retrieved_results, start=1):
        document_id = result["document_id"]
        is_relevant = document_id in expected_set

        if is_relevant and first_relevant_rank is None:
            first_relevant_rank = position

        detailed_results.append(
            {
                "query_id": query_id,
                "rank": position,
                "retrieved_doc_id": document_id,
                "cosine_distance": result["cosine_distance"],
                "relevant": is_relevant,
            }
        )

    def hit_at(k: int) -> int:
        return int(
            first_relevant_rank is not None
            and first_relevant_rank <= k
        )

    reciprocal_rank = (
        1.0 / first_relevant_rank
        if first_relevant_rank is not None
        else 0.0
    )

    summary = {
        "query_id": query_id,
        "expected_doc_ids": "|".join(sorted(expected_set)),
        "first_relevant_rank": first_relevant_rank or "",
        "hit_at_1": hit_at(1),
        "hit_at_3": hit_at(3),
        "hit_at_5": hit_at(5),
        "reciprocal_rank": reciprocal_rank,
    }

    return detailed_results, summary


def calculate_aggregate_metrics(
    summaries: list[dict],
) -> dict:
    """Calculate mean retrieval metrics across all queries."""
    if not summaries:
        raise ValueError("Cannot evaluate an empty result set.")

    count = len(summaries)

    return {
        "query_count": count,
        "hit_at_1": sum(s["hit_at_1"] for s in summaries) / count,
        "hit_at_3": sum(s["hit_at_3"] for s in summaries) / count,
        "hit_at_5": sum(s["hit_at_5"] for s in summaries) / count,
        "mrr": sum(s["reciprocal_rank"] for s in summaries) / count,
    }


def write_csv(path: Path, rows: list[dict]) -> None:
    """Write structured evaluation results to CSV."""
    if not rows:
        raise ValueError(f"No results available for {path.name}")

    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=list(rows[0].keys()),
        )
        writer.writeheader()
        writer.writerows(rows)


def export_results(
    detailed_results: list[dict],
    summaries: list[dict],
) -> dict:
    """Export retrieval evidence and return aggregate metrics."""
    write_csv(RETRIEVAL_RESULTS_PATH, detailed_results)
    write_csv(EVALUATION_SUMMARY_PATH, summaries)

    return calculate_aggregate_metrics(summaries)
