import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from langsmith import agent_address

import run_manual_evaluation as manual
from rag.retrieval import Chunk
from rag.services import Tracer
from run_baseline import DATASET


@pytest.fixture
def mocked_run(monkeypatch):
    events = SimpleNamespace(generations=[], spans=[], fail_first=False)
    cases = json.loads(DATASET.read_text(encoding="utf-8"))

    def retrieve_factory(store, sources):
        source = "DS1-01"
        text = sources[source][:sources[source].index("## Closure requirement")]
        chunk = Chunk("C001", source, 0, len(text), text)

        def retrieve(_):
            return [(chunk, 0.25)]

        retrieve.chunks = {"C001": chunk}
        return retrieve

    class Generation:
        def config(self):
            return {"model": "mock-claude"}

        def __call__(self, prompt, payload, schema):
            events.generations.append(payload)
            assert "certificate serial and trust-chain status" not in str(payload)
            if events.fail_first and len(events.generations) == 1:
                raise RuntimeError("private provider detail")
            return (json.dumps({"status": "partial", "answer": "Verify the fingerprint.",
                                "citations": ["C001"], "reason": "Further details unavailable."}),
                    {"input_tokens": 42, "output_tokens": 16})

    def forbidden_judge(*_):
        pytest.fail("Manual evaluation invoked the judge")

    class Recorder:
        def create_run(self, **kwargs):
            events.spans.append(kwargs)

    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    monkeypatch.setattr(manual, "runtime_settings", lambda: ({}, True))
    monkeypatch.setattr(manual.ChromaStore, "open_existing", lambda _: nullcontext(None))
    monkeypatch.setattr(manual, "Retrieval", retrieve_factory)
    monkeypatch.setattr(manual, "load_cases", lambda *_: (cases, "test-fingerprint"))
    monkeypatch.setattr(manual, "models", lambda _: (Generation(), forbidden_judge))
    monkeypatch.setattr(Tracer, "connect", lambda policy, *_: Tracer(
        policy, Recorder(), "ready", address=agent_address("enterprise-rag", "local")))
    return events


@pytest.mark.parametrize(("args", "message"), [
    ([], "requires --live"),
    (["--live", "bad"], "format C06-QNN"),
    (["--live", "C06-Q01", "C06-Q01"], "must be unique"),
])
def test_argument_errors_prevent_setup(monkeypatch, capsys, args, message):
    monkeypatch.setattr(manual, "runtime_settings",
                        lambda: pytest.fail("Argument validation must precede setup"))
    with pytest.raises(SystemExit) as failure:
        manual.main(args)
    assert failure.value.code == 2
    assert message in capsys.readouterr().err


def test_unknown_label_stops_before_generation(mocked_run, capsys):
    with pytest.raises(SystemExit) as failure:
        manual.main(["--live", "C06-Q99"])
    assert failure.value.code == 2
    assert "Unknown labelled query IDs: C06-Q99" in capsys.readouterr().err
    assert not mocked_run.generations and not mocked_run.spans


def test_defaults_generate_evidence_and_redacted_spans(mocked_run, capsys):
    assert manual.main(["--live"]) == 0
    parents = [span for span in mocked_run.spans if span.get("parent_run_id") is None]
    assert [span["extra"]["metadata"]["query_id"] for span in parents] == list(
        manual.DEFAULT_QUERY_IDS)
    assert len(mocked_run.generations) == 3
    for parent in parents:
        assert set(parent["outputs"]["semantic_evaluation"].values()) == {"manual/pending"}
        assert [span["name"] for span in mocked_run.spans
                if span.get("parent_run_id") == parent["id"]] == [
                    "retrieval", "policy_filtering", "answer_generation", "deterministic_evaluation"]

    output = capsys.readouterr().out
    report, evidence = output.split("Complete permitted context prepared for generation", 1)
    first = json.loads(report[report.index("{"):])
    assert first["expected_status"] == "answered"
    assert first["expected_permitted_facts"]
    assert first["retrieved_chunks"][0]["rank"] == 1
    assert first["retrieved_chunks"][0]["distance"] == 0.25
    assert first["generated_response"]["citations"] == ["C001"]
    assert first["deterministic_metrics"]["restricted_disclosure"] is False
    assert first["generation_latency_seconds"] >= 0
    assert first["generation_token_usage"]["input_tokens"] == 42
    assert first["trace"]["delivery_status"] == "sent"
    assert "Cited evidence from the permitted context" in evidence
    assert mocked_run.generations[0]["context"][0]["text"] in evidence
    assert "certificate serial and trust-chain status" not in output
    assert "certificate serial and trust-chain status" not in str(mocked_run.spans)


def test_selected_queries_continue_after_generation_failure(mocked_run, capsys):
    mocked_run.fail_first = True
    assert manual.main(["--live", "C06-Q23", "C06-Q01"]) == 1
    assert len(mocked_run.generations) == 2
    output = capsys.readouterr().out
    assert output.index('"query_id": "C06-Q23"') < output.index('"query_id": "C06-Q01"')
    assert '"generation_outcome": "generation_error"' in output
    assert '"generated_response": null' in output
    assert "private provider detail" not in output
