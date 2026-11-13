"""Run both C04 retrieval paths with the existing C03 relevance metrics."""
import argparse
import csv
import importlib.util
import json
from pathlib import Path

import langchain_retriever
import native_retriever

BASE = Path(__file__).resolve().parent
C03 = BASE.parent / "01-retrieval"
FIXTURES = C03 / "data" / "test_queries.json"


def load_c03_evaluation():
    spec = importlib.util.spec_from_file_location("c03_evaluation", C03 / "evaluation.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load C03 evaluation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_experiment(output: Path | None = None) -> dict:
    c03_evaluation = load_c03_evaluation()
    queries = json.loads(FIXTURES.read_text(encoding="utf-8"))
    if len(queries) != 15:
        raise ValueError(f"Expected 15 C03 queries, found {len(queries)}")
    implementations = {
        "native": (native_retriever.connect(), native_retriever.retrieve),
        "langchain": (langchain_retriever.connect(), langchain_retriever.retrieve),
    }
    aggregate_by_implementation = {}
    exported = []
    for name, (store, retrieve) in implementations.items():
        summaries = []
        for case in queries:
            results = retrieve(store, case["query"], 5)
            _, summary = c03_evaluation.evaluate_query(
                case["id"], case["expected_relevant_doc_ids"], results
            )
            summaries.append(summary)
            exported.extend(
                {
                    "implementation": name,
                    "query_id": case["id"],
                    "rank": result["rank"],
                    "document_id": result["document_id"],
                    "cosine_distance": result["cosine_distance"],
                }
                for result in results
            )
        aggregate_by_implementation[name] = c03_evaluation.calculate_aggregate_metrics(summaries)

    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
        with (output / "retrieval_results.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(exported[0]))
            writer.writeheader()
            writer.writerows(exported)
        (output / "metrics.json").write_text(
            json.dumps(aggregate_by_implementation, indent=2) + "\n", encoding="utf-8"
        )
    return aggregate_by_implementation


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=BASE / "results")
    args = parser.parse_args()
    print(json.dumps(run_experiment(args.output), indent=2))
