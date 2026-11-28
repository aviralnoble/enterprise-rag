from secrets import compare_digest
from typing import Annotated

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader


api_key_header = APIKeyHeader(name="X-API-Key", scheme_name="APIKey", auto_error=False)


async def authenticate_consumer(
    request: Request, api_key: Annotated[str | None, Security(api_key_header)]
) -> str:
    if api_key:
        # Starlette decodes HTTP header bytes as Latin-1. Recover the original bytes.
        supplied = api_key.encode("latin-1")
        credentials = request.app.state.consumer_credentials
        matches_a = compare_digest(supplied, credentials.consumer_a)
        matches_b = compare_digest(supplied, credentials.consumer_b)
        if matches_a or matches_b:
            consumer_id = "consumer-a" if matches_a else "consumer-b"
            request.state.consumer_id = consumer_id
            return consumer_id

    raise HTTPException(
        status_code=401,
        detail="Invalid or missing API key",
        headers={"WWW-Authenticate": "APIKey"},
    )
