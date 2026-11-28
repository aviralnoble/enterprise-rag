import json
import logging
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


QUERY_BODY_LIMIT = 4096
REQUEST_ID_HEADER = "X-Request-ID"
request_logger = logging.getLogger("uvicorn.error.c07_requests")


class RequestCorrelationMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = perf_counter()
        request_id = str(uuid4())
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        status_code = None

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
                await send(message)
                status_code = message["status"]
                return
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_logger.info(json.dumps({
                "event": "http_request",
                "request_id": request_id,
                "method": scope["method"],
                "path": scope["path"],
                "status_code": status_code,
                "duration_ms": (perf_counter() - started) * 1000,
                "consumer_id": state.get("consumer_id"),
            }))


class QueryBodyLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        prefixed_path = f"{scope.get('root_path', '')}/query"
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] not in ("/query", prefixed_path)
        ):
            await self.app(scope, receive, send)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > QUERY_BODY_LIMIT:
                response = JSONResponse(
                    {"detail": f"Request body exceeds {QUERY_BODY_LIMIT} bytes"},
                    status_code=413,
                )
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        # Replay the complete body once, then forward any further receive calls.
        replay: Message | None = {
            "type": "http.request", "body": bytes(body), "more_body": False
        }

        async def receive_body() -> Message:
            nonlocal replay
            if replay is None:
                return await receive()
            message, replay = replay, None
            return message

        await self.app(scope, receive_body, send)
