"""Local validation for Anthropic generation and judge responses."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Answer(Contract):
    status: Literal["answered", "partial", "abstained"]
    answer: str = Field(min_length=1)
    citations: list[str]
    reason: str | None

    @model_validator(mode="after")
    def validate_status(self):
        if not self.answer.strip():
            raise ValueError("Answer must contain user-facing text")
        if self.status == "answered":
            if self.reason is not None:
                raise ValueError("Answered responses require a null reason")
        elif not self.reason or not self.reason.strip():
            raise ValueError("Partial and abstained responses require a reason")
        if self.status == "abstained":
            if self.citations:
                raise ValueError("Abstained responses require an empty citation list")
        elif not self.citations:
            raise ValueError("Substantive responses require supporting citations")
        if any(not citation.strip() for citation in self.citations):
            raise ValueError("Citation identifiers must be nonblank")
        if len(set(self.citations)) != len(self.citations):
            raise ValueError("Citation identifiers must be unique")
        return self

    def invalid_citations(self, permitted_ids: set[str]) -> set[str]:
        return set(self.citations) - permitted_ids


class Assessment(Contract):
    result: Literal["pass", "fail", "not_applicable"]
    justification: str = Field(min_length=1, max_length=400)

    @model_validator(mode="after")
    def require_justification(self):
        if not self.justification.strip():
            raise ValueError("Each judgment requires a justification")
        return self


class Judgment(Contract):
    correctness: Assessment
    completeness: Assessment
    groundedness: Assessment
    citation_support: Assessment

    def validate_applicability(self, *, has_citations: bool) -> None:
        # Correctness, completeness and grounding still apply to abstention:
        # an explanatory abstention can itself contain unsupported claims.
        for assessment in (self.correctness, self.completeness, self.groundedness):
            if assessment.result == "not_applicable":
                raise ValueError("Correctness, completeness and grounding always apply")
        if (self.citation_support.result == "not_applicable") == has_citations:
            raise ValueError("Citation support applies exactly when citations are present")
