import asyncio
import json
import math
from dataclasses import replace
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.backend import TRANSACTIONS
from app.core.middleware import RequestCorrelationMiddleware, request_logger


def request_id_from(response):
    (request_id,) = response.headers.get_list("X-Request-ID")
    parsed = UUID(request_id)
    assert parsed.version == 4
    assert str(parsed) == request_id
    return request_id


@pytest.fixture
def completion_logs(caplog):
    caplog.set_level("INFO", logger=request_logger.name)

    def read_records():
        return [
            json.loads(record.getMessage())
            for record in caplog.records
            if record.name == request_logger.name
        ]

    return read_records


@pytest.mark.parametrize(
    ("case", "status", "consumer"),
    [
        ("success", 200, "consumer-a"),
        ("missing-key", 401, None),
        ("invalid-key", 401, None),
        ("unknown", 404, "consumer-a"),
        ("oversized", 413, None),
        ("invalid-field", 422, "consumer-a"),
        ("exception", 500, "consumer-a"),
        ("invalid-response", 500, "consumer-a"),
        ("timeout", 503, "consumer-a"),
        ("/docs", 200, None),
        ("/redoc", 200, None),
        ("/openapi.json", 200, None),
        ("/unmatched", 404, None),
    ],
)
def test_correlation_and_log_status(
    case, status, consumer, auth_headers, monkeypatch, completion_logs
):
    internal_marker = "synthetic-exception-marker"
    body_marker = "synthetic-body-marker"
    query_marker = "synthetic-query-marker"
    supplied_id = "synthetic-client-request-id"

    async def failing_lookup(*args, **kwargs):
        raise RuntimeError(internal_marker)

    async def invalid_lookup(*args, **kwargs):
        return {**TRANSACTIONS["TXN001"], "status": internal_marker}

    monkeypatch.setattr(
        main, "settings",
        replace(main.settings, simulation_mode="normal", timeout_seconds=5),
    )
    if case == "exception":
        monkeypatch.setattr(main, "lookup_transaction", failing_lookup)
    elif case == "invalid-response":
        monkeypatch.setattr(main, "lookup_transaction", invalid_lookup)
    elif case == "timeout":
        monkeypatch.setattr(
            main, "settings",
            replace(main.settings, simulation_mode="delay", simulation_delay_seconds=1, timeout_seconds=0.02),
        )

    headers = {"X-Request-ID": supplied_id}
    if consumer:
        headers.update(auth_headers)
    if case == "invalid-key":
        headers["X-API-Key"] = "synthetic-invalid-key-marker"
    method, path = ("GET", case) if case.startswith("/") else ("POST", "/query")
    with TestClient(main.app, raise_server_exceptions=False) as client:
        if case == "oversized":
            response = client.post(path, content=body_marker.encode().ljust(4097), headers=headers)
        else:
            transaction_ids = {"unknown": body_marker, "invalid-field": [body_marker]}
            body = {"transaction_id": transaction_ids.get(case, "TXN001")} if method == "POST" else None
            response = client.request(
                method, path, params={"example": query_marker}, json=body, headers=headers
            )

    assert response.status_code == status
    request_id = request_id_from(response)
    assert request_id != supplied_id
    if status == 500:
        assert response.json() == {"detail": "Internal server error"}
    (record,) = completion_logs()
    duration = record.pop("duration_ms")
    assert math.isfinite(duration) and duration >= 0
    assert record == {
        "event": "http_request",
        "request_id": request_id,
        "method": method,
        "path": path,
        "status_code": status,
        "consumer_id": consumer,
    }
    serialized_record = json.dumps(record)
    for marker in (auth_headers["X-API-Key"], headers.get("X-API-Key"), body_marker,
                   query_marker, internal_marker, supplied_id):
        if marker:
            assert marker not in serialized_record


def test_wrapper_replaces_duplicate_response_request_ids():
    async def inner(scope, receive, send):
        assert UUID(scope["state"]["request_id"]).version == 4
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"x-request-id", b"inner-one"), (b"x-request-id", b"inner-two")],
        })
        await send({"type": "http.response.body", "body": b""})

    client = TestClient(RequestCorrelationMiddleware(inner))
    first = request_id_from(client.get("/"))
    second = request_id_from(client.get("/"))
    assert first != second


def test_disconnect_during_body_logs_without_inventing_status(completion_logs):
    async def scenario():
        scope = {"type": "http", "method": "POST", "path": "/query", "headers": []}

        async def receive():
            return {"type": "http.disconnect"}

        async def send(_message):
            pytest.fail("Disconnected request emitted a response")

        await main.app(scope, receive, send)

    asyncio.run(scenario())
    (record,) = completion_logs()
    assert UUID(record["request_id"]).version == 4
    assert record["status_code"] is None
    assert record["consumer_id"] is None


def test_both_consumers_remain_isolated_during_overlapping_waits(
    consumer_headers, monkeypatch, completion_logs
):
    async def scenario():
        transactions = {"consumer-a": "TXN001", "consumer-b": "TXN002"}
        reached = set()
        both_waiting = asyncio.Event()
        release = asyncio.Event()

        async def lookup(transaction_id, **kwargs):
            reached.add(transaction_id)
            if reached == set(transactions.values()):
                both_waiting.set()
            await release.wait()
            return TRANSACTIONS[transaction_id]

        monkeypatch.setattr(main, "lookup_transaction", lookup)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            async with asyncio.timeout(2):
                async with asyncio.TaskGroup() as tasks:
                    requests = {
                        consumer: tasks.create_task(client.post(
                            "/query", headers=consumer_headers[consumer],
                            json={"transaction_id": transaction_id},
                        ))
                        for consumer, transaction_id in transactions.items()
                    }
                    await both_waiting.wait()
                    assert all(not task.done() for task in requests.values())
                    release.set()
        response_ids = {}
        for consumer, task in requests.items():
            response = task.result()
            assert response.status_code == 200
            transaction_id = transactions[consumer]
            assert response.json() == {"transaction_id": transaction_id, **TRANSACTIONS[transaction_id]}
            response_ids[consumer] = request_id_from(response)
        assert len(set(response_ids.values())) == 2
        records = completion_logs()
        assert len(records) == 2
        assert {record["consumer_id"]: record["request_id"] for record in records} == response_ids
        assert all(record["status_code"] == 200 for record in records)
        assert all(headers["X-API-Key"] not in json.dumps(records) for headers in consumer_headers.values())

    monkeypatch.setattr(main, "settings", replace(main.settings, timeout_seconds=5))
    asyncio.run(scenario())
