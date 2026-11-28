import asyncio
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .core.auth import authenticate_consumer
from .services.backend import backend_is_ready, lookup_transaction
from .config import ConsumerCredentials, QuerySettings, RateLimitSettings
from .core.middleware import (
    QUERY_BODY_LIMIT,
    REQUEST_ID_HEADER,
    QueryBodyLimitMiddleware,
    RequestCorrelationMiddleware,
)
from .core.rate_limit import SlidingWindowRateLimiter
from .models.schemas import (
    ErrorResponse,
    HealthResponse,
    NotReadyResponse,
    QueryRequest,
    QueryResponse,
    ReadyResponse,
)


settings = QuerySettings.from_environment()
rate_limiter = SlidingWindowRateLimiter(RateLimitSettings.from_environment())
fastapi_app = FastAPI(title="Message/File Tracking API", version="0.1.0")
fastapi_app.state.consumer_credentials = ConsumerCredentials.from_environment()
fastapi_app.add_middleware(QueryBodyLimitMiddleware)

request_id_header = {
    "description": "Server-generated request identifier.",
    "schema": {"type": "string", "format": "uuid"},
}
query_responses = {
    200: {},
    401: {
        "model": ErrorResponse,
        "description": "Invalid or missing API key",
        "headers": {
            "WWW-Authenticate": {
                "description": "Lab-specific APIKey challenge.",
                "schema": {"type": "string", "enum": ["APIKey"]},
            },
        },
    },
    404: {"model": ErrorResponse, "description": "Transaction not found"},
    413: {"model": ErrorResponse, "description": "Request body exceeds the byte limit"},
    429: {
        "model": ErrorResponse,
        "description": "Rate limit exceeded",
        "headers": {
            "Retry-After": {
                "description": "Estimated minimum seconds before quota is available.",
                "schema": {"type": "integer", "minimum": 1},
            },
        },
    },
    500: {"model": ErrorResponse, "description": "Internal server error"},
    503: {"model": ErrorResponse, "description": "Backend execution timed out"},
}
for response in query_responses.values():
    response.setdefault("headers", {})[REQUEST_ID_HEADER] = request_id_header


@fastapi_app.exception_handler(Exception)
async def handle_unexpected_error(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@fastapi_app.post(
    "/query",
    response_model=QueryResponse,
    description=(
        f"Look up a transaction by ID. The request body limit is {QUERY_BODY_LIMIT} bytes. "
        "The execution deadline applies only to the backend lookup."
    ),
    responses=query_responses,
)
async def query_transaction(
    body: QueryRequest, consumer_id: Annotated[str, Depends(authenticate_consumer)]
):
    retry_after = await rate_limiter.admit(consumer_id)
    if retry_after is not None:
        raise HTTPException(
            status_code=429, detail="Rate limit exceeded", headers={"Retry-After": str(retry_after)}
        )

    transaction_id = body.transaction_id
    deadline = asyncio.timeout(settings.timeout_seconds)
    try:
        async with deadline:
            transaction = await lookup_transaction(
                transaction_id,
                simulation_mode=settings.simulation_mode,
                simulation_delay_seconds=settings.simulation_delay_seconds,
            )
    except TimeoutError:
        if not deadline.expired():
            raise
        raise HTTPException(status_code=503, detail="Backend execution timed out") from None

    if transaction is None:
        raise HTTPException(status_code=404, detail="Transaction not found")

    return {"transaction_id": transaction_id, **transaction}


@fastapi_app.get(
    "/health",
    response_model=HealthResponse,
    description="Confirm that the application can respond without checking the backend.",
    responses={200: {"headers": {REQUEST_ID_HEADER: request_id_header}}},
)
async def health() -> HealthResponse:
    return HealthResponse(status="healthy")


@fastapi_app.get(
    "/ready",
    response_model=ReadyResponse,
    description="Check whether the in-memory transaction store is initialized and non-empty.",
    responses={
        200: {"headers": {REQUEST_ID_HEADER: request_id_header}},
        503: {
            "model": NotReadyResponse,
            "description": "Transaction store unavailable",
            "headers": {REQUEST_ID_HEADER: request_id_header},
        },
        500: {
            "model": ErrorResponse,
            "description": "Unexpected application failure",
            "headers": {REQUEST_ID_HEADER: request_id_header},
        },
    },
)
async def ready() -> ReadyResponse | JSONResponse:
    if backend_is_ready():
        return ReadyResponse(status="ready")

    result = NotReadyResponse(status="not_ready")
    return JSONResponse(status_code=503, content=result.model_dump())


generate_openapi = fastapi_app.openapi


def openapi_with_validation_header():
    # Keep FastAPI's generated validation schema and annotate only its response header.
    schema = generate_openapi()
    validation_response = schema["paths"]["/query"]["post"]["responses"]["422"]
    validation_response.setdefault("headers", {})[REQUEST_ID_HEADER] = request_id_header
    return schema


fastapi_app.openapi = openapi_with_validation_header
app = RequestCorrelationMiddleware(fastapi_app)
