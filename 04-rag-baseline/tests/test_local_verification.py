import sys

import pytest

from evaluation.fixture_generation import generate_fixture_answer
from rag.pipeline import Pipeline
from rag.policy import Policy
from rag.retrieval import C05, Chunk
from run_local_verification import block_network, main


@pytest.fixture
def synthetic_policy(monkeypatch, tmp_path):
    config = tmp_path / "policy.json"
    config.write_text('{"test": "restricted token"}', encoding="utf-8")
    monkeypatch.setattr("rag.policy.POLICY", config)
    source = "allowed excerpt; restricted token; second excerpt"
    return source, Policy({"source": source})


def ask(policy, text, spans, question, generator=generate_fixture_answer):
    chunks = [(Chunk(str(start), "source", start, end, text[start:end]), 0.1)
              for start, end in spans]
    return Pipeline(lambda _: chunks, policy, generator).ask(question)


def test_generation_changes_with_context(synthetic_policy, monkeypatch):
    text, policy = synthetic_policy

    def forbidden(*_args, **_kwargs):
        pytest.fail("The generation double tried to open a file")

    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr("io.open", forbidden)
    question = "allowed excerpt\nsecond excerpt"
    full = ask(policy, text, [(0, len(text))], question)
    partial = ask(policy, text, [(0, len("allowed excerpt"))], question)
    empty = ask(policy, text, [], question)
    assert full.answer.status == "answered"
    assert full.answer.answer == "allowed excerpt\nsecond excerpt"
    assert full.answer.citations == ["0"]
    assert partial.answer.status == "partial"
    assert partial.answer.answer == "allowed excerpt"
    assert partial.answer.citations == ["0"]
    assert empty.answer.status == "abstained"
    assert empty.answer.citations == []


def test_policy_mixed_and_restricted_only(synthetic_policy):
    text, policy = synthetic_policy
    restricted = "restricted token"
    start = text.index(restricted)
    mixed = ask(policy, text, [(0, len(text))], f"allowed excerpt\n{restricted}")
    blocked = ask(policy, text, [(start, start + len(restricted))], restricted)
    assert mixed.answer.status == "partial"
    assert mixed.answer.answer == "allowed excerpt"
    assert mixed.disclosure is False
    assert blocked.answer.status == "abstained"
    assert blocked.answer.citations == []
    assert blocked.context == []
    assert blocked.disclosure is False


@pytest.mark.parametrize(("raw", "status"), [
    ("not JSON", "invalid_answer"),
    ('{"status":"answered","answer":"unsupported","citations":["missing"],"reason":null}',
     "invalid_citations"),
])
def test_invalid_generator_rejected(synthetic_policy, raw, status):
    text, policy = synthetic_policy
    outcome = ask(policy, text, [(0, len(text))], "allowed excerpt", lambda *_: (raw, None))
    assert outcome.answer is None
    assert outcome.status == status


def test_network_guard_rejects_connection_before_io():
    # Simulate the socket audit event without installing a process-wide hook in pytest.
    with pytest.raises(RuntimeError, match="Network access is disabled"):
        block_network("socket.connect", (None, ("example.invalid", 443)))


def test_output_cannot_target_historical_store(monkeypatch, capsys):
    output = C05 / ".chroma" / "verification"
    monkeypatch.setattr(sys, "argv", ["local-verification", "--output", str(output)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "outside the historical Chroma stores" in capsys.readouterr().err


def test_existing_output_is_refused(monkeypatch, tmp_path):
    sentinel = tmp_path / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["local-verification", "--output", str(tmp_path)])
    with pytest.raises(FileExistsError):
        main()
    assert sentinel.read_text(encoding="utf-8") == "keep"
