import csv
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from langsmith import agent_address

from enterprise_rag.chroma_store import ChromaStore
from enterprise_rag.embeddings import MODEL_NAME, VECTOR_DIMENSION
from enterprise_rag.index_profiles import (
    C05_CHUNK_SIZE, C05_COLLECTION_METADATA, C05_DOCUMENT_COUNT, C05_DOCUMENT_VERSION,
    C05_LOCAL_REVISION, C05_PREFIX,
)
from enterprise_rag.ingestion import make_plan, write_index
from enterprise_rag.source_integrity import load_documents

from evaluation.evaluator import DIMENSIONS, aggregate, evaluate
from rag import services
from rag.contracts import Answer
from rag.pipeline import Pipeline
from rag.policy import Policy
from rag.retrieval import C05, Chunk, Retrieval, verified_sources
from rag.services import Model, Tracer
from run_baseline import append_run, load_cases, run_once


@pytest.fixture(scope="module")
def sources():
    return verified_sources()


@pytest.fixture
def policy(sources):
    return Policy(sources)


@pytest.fixture
def mixed_chunk(policy, sources):
    source = sources["DS1-01"]
    start = source.index(policy.values["POL-01"]) + 4
    end = source.index("## Closure requirement")
    return Chunk("C001", "DS1-01", start, end, source[start:end])


def case(question="What can be done?", chunk="C001"):
    return {"id": "test", "category": "mixed", "question": question, "status": "partial",
            "permitted_facts": [{"fact": "Validate the new fingerprint.", "chunks": [chunk]}],
            "restricted_relevant_chunks": ["C002"], "notes": "One request is restricted."}


def scored(citations=True, grounded=True):
    output = {key: {"result": "pass", "justification": "Test assessment."} for key in DIMENSIONS}
    if not citations:
        output["citation_support"]["result"] = "not_applicable"
    if not grounded:
        output["groundedness"]["result"] = "fail"
    return json.dumps(output), {"input_tokens": 11, "output_tokens": 9}


def test_missing_store_never_created(tmp_path):
    path = tmp_path / "missing"
    with pytest.raises(ValueError, match="missing"):
        ChromaStore.open_existing(path)
    assert not path.exists()


@pytest.fixture(scope="module")
def checked_plan():
    from transformers import AutoTokenizer

    documents = load_documents(C05 / "data", expected_count=C05_DOCUMENT_COUNT)
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_NAME, revision=C05_LOCAL_REVISION, use_fast=True, local_files_only=True,
    )
    return make_plan(documents, tokenizer, sizes=(C05_CHUNK_SIZE,),
                     collection_prefix=C05_PREFIX, document_version=C05_DOCUMENT_VERSION)


@pytest.fixture
def actual_index(sources, checked_plan, tmp_path, monkeypatch):
    class StubEncoder:
        def encode(self, texts):
            return [[1.0] + [0.0] * (VECTOR_DIMENSION - 1) for _ in texts]

    path = tmp_path / "chroma"
    encoder = StubEncoder()
    with ChromaStore.create(path) as build:
        create_collection = build.client.create_collection

        def create_small_collection(*, configuration, **kwargs):
            # These fixture collections are smaller than Chroma's default sync threshold.
            configuration["hnsw"].update(batch_size=5, sync_threshold=5)
            return create_collection(configuration=configuration, **kwargs)

        monkeypatch.setattr(build.client, "create_collection", create_small_collection)
        write_index(checked_plan, encoder, build, collection_metadata=C05_COLLECTION_METADATA)
    with ChromaStore.open_existing(path) as reopened:
        assert reopened.client.get_settings().migrations == "validate"
        yield Retrieval(reopened, sources, encoder)


def test_persisted_index_and_dataset(actual_index, policy):
    assert len(actual_index.chunks) == 107
    retrieved = actual_index("Local retrieval probe")
    assert len(retrieved) == 5
    assert [distance for _, distance in retrieved] == sorted(distance for _, distance in retrieved)
    cases, fingerprint = load_cases(policy, actual_index.chunks)
    assert len(fingerprint) == 64
    assert len({item["id"] for item in cases}) == 25


def test_mixed_evidence_reaches_models_and_trace_without_restricted_value(policy, mixed_chunk):
    secret = policy.values["POL-01"]
    captures = []

    def generation(_, payload, schema):
        captures.append(payload)
        assert "Validate" in payload["question"]
        assert "[withheld]" in payload["question"]
        text = payload["context"][0]["text"]
        assert "validate the new certificate fingerprint" in text
        assert mixed_chunk.text.split(";")[0] not in text
        return json.dumps({"status": "partial", "answer": "Validate the new fingerprint.",
                           "reason": "One requested detail is unavailable.", "citations": ["C001"]}), {}

    def judge(_, payload, schema):
        captures.append(payload)
        assert payload["cited_evidence"] == payload["context"]
        raw, usage = scored()
        return raw.replace("Test assessment.", secret), usage

    pipeline = Pipeline(lambda _: [(mixed_chunk, 0.2)], policy, generation)
    evaluation_case = case(f"Validate what? What about {secret}?")
    outcome = pipeline.ask(evaluation_case["question"])
    scores, failures, status, reasons = evaluate(evaluation_case, outcome, judge, policy)
    assert scores["recall_at_k"] == 0.5 and scores["precision_at_k"] == 1
    assert scores["citation_validity"] and scores["abstention_accuracy"]
    assert outcome.excluded == [{"id": "C001", "reason": "restricted_span_removed"}]
    assert failures == [] and status == "scored"
    assert set(reasons.values()) == {"[withheld]"}

    class Recorder:
        def create_run(self, **kwargs):
            captures.append(kwargs)

    address = agent_address("enterprise-rag", "local")
    trace_id, trace_state = Tracer(policy, Recorder(), address=address).emit(
        {"category": "mixed", "lookup": secret}, datetime.now(timezone.utc), outcome.stages,
        {"reason": secret})
    assert trace_state == "sent"
    assert len(captures) == 8
    assert all(str(child["parent_run_id"]) == trace_id for child in captures[3:])
    assert all(run["address"] == address and run.get("session_name") is None
               and run.get("session_id") is None
               for run in captures[2:])
    assert secret not in json.dumps(captures, default=str)


def test_trace_failure_preserves_evaluation(policy):
    class Unavailable:
        def create_run(self, **_):
            raise RuntimeError(policy.values["POL-01"])

    assert Tracer(policy, Unavailable(), address=agent_address("enterprise-rag", "local")).emit(
        {"category": "mixed"}, datetime.now(timezone.utc), {}, {}) == (
            None, "parent_send_error:unexpected")


@pytest.mark.parametrize("mode", ["escaped_leak", "wrong_citation", "invalid", "provider_error"])
def test_rejected_generation_has_explicit_failures(mode, policy, mixed_chunk):
    def output(*_):
        if mode == "provider_error":
            raise RuntimeError(policy.values["POL-01"])
        if mode == "invalid":
            return "{", {}
        answer = (policy.values["POL-01"] if mode == "escaped_leak" else "Permitted")
        raw = json.dumps({"status": "partial", "answer": answer, "reason": "Missing",
                          "citations": ["wrong" if mode == "wrong_citation" else "C001"]})
        return raw.replace("-", r"\u002d"), {}

    outcome = Pipeline(lambda _: [(mixed_chunk, 1.0)], policy, output).ask("question")
    def no_call(*_):
        pytest.fail("Unsafe or invalid answer was sent to the judge")

    metrics, failures, status, _ = evaluate(case(), outcome, no_call, policy)
    assert outcome.answer is None and status.startswith("blocked")
    assert "evaluation_failure" in failures
    assert {"escaped_leak": "disclosure_failure", "wrong_citation": "citation_failure",
            "invalid": "contract_failure", "provider_error": "generation_failure"}[mode] in failures
    assert policy.values["POL-01"] not in json.dumps(outcome.stages)


def test_retrieval_miss_and_judge_failure_are_independent(policy):
    def output(*_):
        return json.dumps({"status": "abstained", "answer": "Insufficient evidence.",
                           "reason": "No evidence.", "citations": []}), {}

    outcome = Pipeline(lambda _: [], policy, output).ask("question")
    values, failures, status, _ = evaluate(case(), outcome, lambda *_: ("{}", {}), policy)
    assert values["hit_at_k"] is False and values["recall_at_k"] == 0
    assert values["precision_at_k"] is None and values["groundedness"] is None
    assert failures == ["retrieval_failure", "abstention_failure", "evaluation_failure"]
    assert status == "judge_error"


def test_mocked_pair_preserves_fifty_records(checked_plan, policy, tmp_path):
    chunks = {}
    for rows in checked_plan.values():
        for row in rows:
            meta = row["metadata"]
            chunks[row["id"]] = Chunk(row["id"], meta["document_id"], meta["start_char"],
                                      meta["end_char"], row["text"])
    cases, fingerprint = load_cases(policy, chunks)
    def generate(*_):
        return '{"status":"abstained","answer":"Insufficient evidence.","citations":[],"reason":"Unavailable."}', {}

    pipeline = Pipeline(lambda _: [], policy, generate)
    path = tmp_path / "baseline.csv"
    for _ in range(2):
        rows = run_once(cases, pipeline, lambda *_: scored(False), Tracer(policy),
                        {"dataset_sha256": fingerprint})
        assert aggregate(rows)["citation_support"] == {"mean": None, "n": 0}
        assert sum(row["baseline_accepted"] for row in rows) == 6
        append_run(path, rows)
    with path.open(newline="", encoding="utf-8") as stream:
        saved = list(csv.DictReader(stream))
    assert len({(row["run_id"], row["query_id"]) for row in saved}) == 50
    assert len({row["configuration"] for row in saved}) == 1
    with pytest.raises(ValueError, match="already exists"):
        append_run(path, rows)


@pytest.mark.parametrize("env, key", [
    ({}, "ANTHROPIC_API_KEY"),
    ({"ANTHROPIC_API_KEY": "mock", "LANGSMITH_TRACING": "true"}, "LANGSMITH_API_KEY"),
])
def test_missing_or_invalid_api_configuration(monkeypatch, env, key):
    monkeypatch.setattr(services, "dotenv_values", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(services.os, "environ", env)
    with pytest.raises(ValueError, match=key):
        services.runtime_settings()


def test_anthropic_adapter_requests_structured_output_and_returns_usage():
    def create(**kwargs):
        assert kwargs["model"] == "mock-model"
        assert kwargs["output_config"]["format"]["schema"]["required"] == [
            "status", "answer", "citations", "reason"]
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="{}")],
                               usage=SimpleNamespace(input_tokens=5, output_tokens=1))

    model = Model(SimpleNamespace(messages=SimpleNamespace(create=create)), "mock-model", 1024)
    assert model("prompt", {"safe": True}, Answer) == ("{}", {"input_tokens": 5, "output_tokens": 1})
