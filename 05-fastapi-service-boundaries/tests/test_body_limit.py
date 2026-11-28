import asyncio
import json

import pytest

from app import main


VALID_BODY = b'{"transaction_id":"TXN001"}'
EXPECTED_ERROR = {"detail": "Request body exceeds 4096 bytes"}
def test_exact_body_limit_allows_query(client):
    response = client.post(
        "/query", content=VALID_BODY.ljust(4096), headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 200
    assert response.json()["transaction_id"] == "TXN001"


@pytest.mark.parametrize(
    "body",
    [
        VALID_BODY.ljust(4097),
        b"x" * 8192,
    ],
    ids=["one-byte-over", "oversized-malformed-json"],
)
def test_oversized_bodies_are_rejected_before_lookup(client, monkeypatch, body):
    async def unexpected_lookup(_, **_simulation):
        pytest.fail("Oversized body reached the backend")

    monkeypatch.setattr(main, "lookup_transaction", unexpected_lookup)
    response = client.post("/query", content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 413
    assert response.json() == EXPECTED_ERROR


def test_body_limit_counts_utf8_bytes(client):
    body = json.dumps({"transaction_id": "TXN001", "extra": "é" * 2048}, ensure_ascii=False)
    encoded = body.encode("utf-8")
    assert len(body) < 4096 < len(encoded)

    response = client.post("/query", content=encoded, headers={"Content-Type": "application/json"})

    assert response.status_code == 413
    assert response.json() == EXPECTED_ERROR


async def post_asgi(chunks, content_length, auth_headers, path="/query", root_path=""):
    headers = [(b"content-type", b"application/json"), (b"x-api-key", auth_headers["X-API-Key"].encode())]
    if content_length is not None:
        headers.append((b"content-length", content_length))
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "root_path": root_path,
        "query_string": b"",
        "headers": headers,
    }
    messages = iter(
        {"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
        for index, chunk in enumerate(chunks)
    )
    sent = []

    async def receive():
        return next(messages, {"type": "http.disconnect"})

    async def send(message):
        sent.append(message)

    await main.app(scope, receive, send)
    response_body = b"".join(
        message.get("body", b"") for message in sent if message["type"] == "http.response.body"
    )
    return sent[0]["status"], json.loads(response_body)


@pytest.mark.parametrize("content_length", [None, b"32"], ids=["omitted", "understated"])
def test_asgi_limit_counts_actual_bytes_across_messages(content_length, auth_headers):
    body = VALID_BODY.ljust(4097)
    chunks = [body[:16], body[16:4096], body[4096:]]

    assert asyncio.run(post_asgi(chunks, content_length, auth_headers)) == (413, EXPECTED_ERROR)


def test_asgi_replays_split_json_at_exact_limit(auth_headers):
    body = VALID_BODY.ljust(4096)
    status, result = asyncio.run(post_asgi([body[:16], body[16:]], None, auth_headers))

    assert status == 200
    assert result["transaction_id"] == "TXN001"


def test_asgi_limit_applies_with_root_path(auth_headers):
    status, result = asyncio.run(
        post_asgi([VALID_BODY.ljust(4097)], None, auth_headers, "/local/query", "/local")
    )

    assert status == 413
    assert result == EXPECTED_ERROR


@pytest.mark.parametrize("path", ["/docs", "/openapi.json"])
def test_documentation_routes_are_unaffected(client, path):
    assert client.request("GET", path, content=b" " * 4097).status_code == 200
