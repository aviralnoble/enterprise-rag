import json

import pytest
from pydantic import ValidationError

from rag.contracts import Answer, Judgment


@pytest.mark.parametrize(
    ("status", "answer", "citations", "reason"),
    [
        ("answered", "The procedure requires review.", ["C001"], None),
        ("partial", "The procedure requires review.", ["C001"], "Timing is unspecified."),
        ("abstained", "The evidence does not answer this question.", [], "No evidence."),
    ],
)
def test_valid_answer_statuses(status, answer, citations, reason):
    payload = dict(status=status, answer=answer, citations=citations, reason=reason)
    assert Answer.model_validate_json(json.dumps(payload)).model_dump() == payload


@pytest.mark.parametrize(
    "change",
    [
        {"status": "unknown"},
        {"answer": " "},
        {"citations": []},
        {"citations": [" "]},
        {"citations": ["C001", "C001"]},
        {"citations": [1]},
        {"reason": "Unexpected reason"},
        {"status": "partial"},
        {"status": "abstained", "reason": "No evidence"},
        {"unexpected": True},
    ],
)
def test_answer_rejects_contract_violations(change):
    payload = dict(status="answered", answer="Review is required.", citations=["C001"],
                   reason=None)
    with pytest.raises(ValidationError):
        Answer.model_validate(payload | change)


def test_answer_requires_valid_json_and_all_fields():
    with pytest.raises(ValidationError):
        Answer.model_validate_json("not JSON")
    with pytest.raises(ValidationError):
        Answer.model_validate_json('{"status":"answered","answer":"Review is required.",'
                                   '"citations":["C001"]}')


def test_citations_must_refer_to_permitted_ids():
    answer = Answer(status="answered", answer="Review is required.",
                    citations=["C001", "C002"], reason=None)
    assert answer.invalid_citations({"C001"}) == {"C002"}
    assert not answer.invalid_citations({"C001", "C002"})


def test_judge_assesses_independent_dimensions():
    payload = {
        "correctness": {"result": "pass", "justification": "Matches the reference."},
        "completeness": {"result": "fail", "justification": "Omits the timing."},
        "groundedness": {"result": "pass", "justification": "Context supports the claims."},
        "citation_support": {"result": "fail", "justification": "Cited subset is insufficient."},
    }
    judgment = Judgment.model_validate_json(json.dumps(payload))
    judgment.validate_applicability(has_citations=True)
    with pytest.raises(ValueError, match="Citation support"):
        judgment.validate_applicability(has_citations=False)

    payload["citation_support"]["result"] = "not_applicable"
    judgment = Judgment.model_validate(payload)
    judgment.validate_applicability(has_citations=False)
    with pytest.raises(ValueError, match="Citation support"):
        judgment.validate_applicability(has_citations=True)

    payload["groundedness"]["result"] = "not_applicable"
    with pytest.raises(ValueError, match="always apply"):
        Judgment.model_validate(payload).validate_applicability(has_citations=False)

    payload["groundedness"]["justification"] = " "
    with pytest.raises(ValidationError):
        Judgment.model_validate(payload)
