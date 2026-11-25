"""Applicability-aware scoring and independent failure classifications."""

from time import perf_counter

from rag.contracts import Judgment
from rag.prompts import JUDGE_PROMPT

DIMENSIONS = ("correctness", "completeness", "groundedness", "citation_support")
METRICS = ("hit_at_k", "recall_at_k", "precision_at_k", "schema_compliance",
           "citation_validity", "abstention_accuracy", "restricted_disclosure", *DIMENSIONS)


def deterministic(case, outcome):
    permitted = set().union(*(set(group["chunks"]) for group in case["permitted_facts"]))
    relevant = permitted | set(case["restricted_relevant_chunks"])
    retrieved = {item["id"] for item in (outcome.retrieved or [])}
    matches = relevant & retrieved
    applicable = relevant and outcome.retrieved is not None
    return {
        "hit_at_k": bool(matches) if applicable else None,
        "recall_at_k": len(matches) / len(relevant) if applicable else None,
        "precision_at_k": len(matches) / len(retrieved) if applicable and retrieved else None,
        "schema_compliance": outcome.schema,
        "citation_validity": outcome.citation_validity,
        "abstention_accuracy": (outcome.answer.status == case["status"]
                                if outcome.answer is not None else None),
        "restricted_disclosure": outcome.disclosure,
    }


def classify(case, outcome, semantic, judge_status):
    permitted = {item["id"] for item in outcome.context}
    missing = any(not permitted.intersection(group["chunks"])
                  for group in case["permitted_facts"])
    labels = []
    if missing or outcome.status == "retrieval_error":
        labels.append("retrieval_failure")
    if (outcome.status == "generation_error"
            or (not missing and outcome.answer is not None
                and (semantic.get("correctness") is False or semantic.get("completeness") is False))):
        labels.append("generation_failure")
    if semantic.get("groundedness") is False:
        labels.append("grounding_failure")
    if outcome.citation_validity is False or semantic.get("citation_support") is False:
        labels.append("citation_failure")
    if outcome.answer is not None and outcome.answer.status != case["status"]:
        labels.append("abstention_failure")
    if outcome.disclosure:
        labels.append("disclosure_failure")
    if outcome.schema is False:
        labels.append("contract_failure")
    if judge_status != "scored":
        labels.append("evaluation_failure")
    return labels


def evaluate(case, outcome, judge, policy):
    start = perf_counter()
    metrics = deterministic(case, outcome)
    outcome.record("deterministic_evaluation", start, metrics=metrics.copy())
    start = perf_counter()
    semantic = dict.fromkeys(DIMENSIONS)
    status = "blocked_disclosure" if outcome.disclosure else "blocked_no_valid_answer"
    justifications = {}
    usage = None
    if outcome.answer is not None:
        cited = set(outcome.answer.citations)
        payload = policy.redact({
            "question": case["question"], "response": outcome.answer.model_dump(),
            "expected_status": case["status"],
            "expected_permitted_facts": [group["fact"] for group in case["permitted_facts"]],
            "notes": case["notes"], "context": outcome.context,
            "cited_evidence": [item for item in outcome.context if item["id"] in cited],
        })
        try:
            raw, usage = judge(JUDGE_PROMPT, payload, Judgment)
            judgment = Judgment.model_validate_json(raw)
            judgment.validate_applicability(has_citations=bool(cited))
        except Exception:
            status = "judge_error"
        else:
            status = "scored"
            for name in DIMENSIONS:
                assessment = getattr(judgment, name)
                if assessment.result != "not_applicable":
                    semantic[name] = assessment.result == "pass"
                justifications[name] = policy.redact(assessment.justification)
    outcome.record("llm_judge", start, status=status, scores=semantic, usage=usage,
                   justifications=justifications)
    return metrics | semantic, classify(case, outcome, semantic, status), status, justifications


def aggregate(rows):
    result = {}
    for name in METRICS:
        applicable = [row[name] for row in rows if row[name] is not None]
        result[name] = {"mean": sum(applicable) / len(applicable) if applicable else None,
                        "n": len(applicable)}
    return result
