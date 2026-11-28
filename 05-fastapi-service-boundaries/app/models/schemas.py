from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(
        strict=True, min_length=1, max_length=64, description="Case-sensitive, non-blank identifier."
    )

    @field_validator("transaction_id")
    @classmethod
    def reject_blank_identifier(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("transaction_id must not be blank")
        return value


class TransactionStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class QueryResponse(BaseModel):
    transaction_id: str
    protocol: str
    partner: str
    status: TransactionStatus
    error_code: str | None


class ErrorResponse(BaseModel):
    detail: str


class HealthResponse(BaseModel):
    status: Literal["healthy"]


class ReadyResponse(BaseModel):
    status: Literal["ready"]


class NotReadyResponse(BaseModel):
    status: Literal["not_ready"]
