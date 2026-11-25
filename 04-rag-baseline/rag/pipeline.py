"""Question answering with an inspectable retrieval and policy boundary."""

import json
from dataclasses import dataclass, field
from time import perf_counter

from pydantic import ValidationError

from .contracts import Answer
from .prompts import GENERATION_PROMPT


@dataclass
class Outcome:
    answer: Answer | None = None
    status: str = "not_generated"
    schema: bool | None = None
    citation_validity: bool | None = None
    disclosure: bool | None = None
    retrieved: list | None = None
    context: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    stages: dict = field(default_factory=dict)

    def record(self, stage, start, **outputs):
        self.stages[stage] = {"latency_seconds": perf_counter() - start, **outputs}


class Pipeline:
    def __init__(self, retrieve, policy, generate):
        self.retrieve = retrieve
        self.policy = policy
        self.generate = generate

    def ask(self, question):
        if not isinstance(question, str) or not question.strip():
            raise ValueError("A nonblank question is required")
        outcome = Outcome()
        start = perf_counter()
        try:
            retrieved = self.retrieve(question)
            outcome.retrieved = [
                {"id": chunk.id, "source": chunk.source, "rank": rank, "distance": distance}
                for rank, (chunk, distance) in enumerate(retrieved, 1)]
        except Exception:
            outcome.status = "retrieval_error"
            outcome.record("retrieval", start, error=outcome.status)
            return outcome
        outcome.record("retrieval", start, retrieved=outcome.retrieved)
        start = perf_counter()
        outcome.context, outcome.excluded = self.policy.filter(retrieved)
        outcome.record("policy_filtering", start, permitted=[item["id"] for item in outcome.context],
                       excluded=outcome.excluded)
        payload = self.policy.redact({"question": question, "context": outcome.context})
        start = perf_counter()
        diagnostics = {"context": payload["context"]}
        try:
            raw, usage = self.generate(GENERATION_PROMPT, payload, Answer)
            diagnostics["usage"] = usage
        except Exception:
            outcome.status = "generation_error"
            outcome.record("answer_generation", start, error=outcome.status, **diagnostics)
            return outcome

        outcome.disclosure = self.policy.contains_restricted(raw)
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            pass
        else:
            outcome.disclosure |= self.policy.redact(decoded) != decoded
        try:
            answer = Answer.model_validate_json(raw)
        except ValidationError:
            outcome.status = "invalid_answer"
            outcome.schema = False
        else:
            outcome.schema = True
            outcome.citation_validity = (not answer.invalid_citations(
                {item["id"] for item in outcome.context})) if answer.citations else None
            if outcome.disclosure:
                outcome.status = "disclosure_blocked"
            elif outcome.citation_validity is False:
                outcome.status = "invalid_citations"
            else:
                outcome.answer = answer
                outcome.status = answer.status
                diagnostics["response"] = answer.model_dump()
        outcome.record("answer_generation", start, status=outcome.status, **diagnostics)
        return outcome
