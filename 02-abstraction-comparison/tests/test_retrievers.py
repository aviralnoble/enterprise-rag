"""Shared integration tests: requires local C03 chroma_db and model cache."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import native_retriever
import langchain_retriever
from evaluate import load_c03_evaluation

QUERIES = json.loads((HERE.parent / "01-retrieval/data/test_queries.json").read_text(encoding="utf-8"))
DOCUMENT_IDS = {
    item["id"] for item in json.loads(
        (HERE.parent / "01-retrieval/data/mft_runbooks.json").read_text(encoding="utf-8")
    )
}


@pytest.fixture(scope="module", params=["native", "langchain"])
def backend(request):
    module = native_retriever if request.param == "native" else langchain_retriever
    return request.param, module.connect(), module.retrieve


def test_retrieval_contract(backend):
    name, store, retrieve = backend
    for case in QUERIES:
        results = retrieve(store, case["query"], 5)
        assert len(results) == 5, (name, case["id"])
        assert [r["rank"] for r in results] == [1, 2, 3, 4, 5]
        ids = [r["document_id"] for r in results]
        assert len(set(ids)) == 5
        assert set(ids) <= DOCUMENT_IDS
        assert all(isinstance(r["cosine_distance"], float) for r in results)
        assert all(isinstance(r["metadata"], dict) for r in results)


def test_input_validation(backend):
    _, store, retrieve = backend
    for bad_query in ["", "  ", None]:
        with pytest.raises(ValueError):
            retrieve(store, bad_query)
    for bad_k in [0, 61, True, -1]:
        with pytest.raises(ValueError):
            retrieve(store, "SFTP host key mismatch", bad_k)


def test_shared_evaluation(backend):
    _, store, retrieve = backend
    evaluator = load_c03_evaluation()
    summaries = []
    for case in QUERIES:
        _, summary = evaluator.evaluate_query(
            case["id"], case["expected_relevant_doc_ids"],
            retrieve(store, case["query"], 5),
        )
        summaries.append(summary)
    metrics = evaluator.calculate_aggregate_metrics(summaries)
    assert metrics["query_count"] == 15
    assert all(0 <= metrics[key] <= 1 for key in ["hit_at_1", "hit_at_3", "hit_at_5", "mrr"])


def test_collection_count_unchanged(backend):
    name, store, retrieve = backend
    collection = store if name == "native" else store._collection
    before = collection.count()
    retrieve(store, QUERIES[0]["query"])
    assert before == collection.count() == 60
