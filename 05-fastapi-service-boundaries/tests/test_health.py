import asyncio
import json
import math
from copy import deepcopy
from dataclasses import replace
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services import backend
from app.config import RateLimitSettings
from app.core.middleware import request_logger
from app.core.rate_limit import SlidingWindowRateLimiter


QUERY = {"transaction_id": "TXN001"}
CLIENT_ID = "synthetic-client-request-id"


def request_id(response):
    (value,) = response.headers.get_list("X-Request-ID")
    parsed = UUID(value)
    assert parsed.version == 4 and str(parsed) == value
    assert value != CLIENT_ID
    return value


@pytest.fixture
def completion_records(caplog):
    caplog.set_level("INFO", logger=request_logger.name)

    def read():
        return [
            json.loads(record.getMessage())
            for record in caplog.records
            if record.name == request_logger.name
        ]

    return read


@pytest.fixture
def lookup_forbidden(monkeypatch):
    async def fail(*args, **kwargs):
        pytest.fail("Operational probe invoked a transaction lookup")

    monkeypatch.setattr(main, "lookup_transaction", fail)
    monkeypatch.setattr(backend, "lookup_transaction", fail)


@pytest.mark.parametrize(
    ("path", "available", "status_code", "body"),
    [
        ("/health", True, 200, {"status": "healthy"}),
        ("/ready", True, 200, {"status": "ready"}),
        ("/ready", False, 503, {"status": "not_ready"}),
    ],
)
def test_operational_contract_and_log(
    path, available, status_code, body, lookup_forbidden, monkeypatch, completion_records
):
    if not available:
        monkeypatch.setattr(backend, "TRANSACTIONS", {})
    original = deepcopy(backend.TRANSACTIONS)
    with TestClient(main.app) as client:
        responses = [
            client.get(path, headers={"X-Request-ID": CLIENT_ID}) for _ in range(2)
        ]
    assert backend.TRANSACTIONS == original
    ids = [request_id(response) for response in responses]
    assert len(set(ids)) == 2
    records = completion_records()
    assert len(records) == 2
    for response, identifier, record in zip(responses, ids, records, strict=True):
        assert response.status_code == status_code
        assert response.json() == body
        assert response.headers["Content-Type"] == "application/json"
        duration = record.pop("duration_ms")
        assert math.isfinite(duration) and duration >= 0
        assert record == {
            "event": "http_request", "request_id": identifier, "method": "GET",
            "path": path, "status_code": status_code, "consumer_id": None,
        }


@pytest.mark.parametrize("store", [None, ["synthetic-record"], {}])
def test_unavailable_backend_leaves_liveness_healthy(store, lookup_forbidden, monkeypatch):
    monkeypatch.setattr(backend, "TRANSACTIONS", store)
    calls = []

    def observed_check():
        calls.append("checked")
        return backend.backend_is_ready()

    monkeypatch.setattr(main, "backend_is_ready", observed_check)
    with TestClient(main.app) as client:
        assert client.get("/ready").status_code == 503
        assert client.get("/health").status_code == 200
    assert calls == ["checked"]


def test_readiness_check_exception_uses_sanitized_500(monkeypatch, completion_records):
    marker = "synthetic-sensitive-readiness-marker"
    calls = []

    def fail():
        calls.append("checked")
        raise RuntimeError(marker)

    monkeypatch.setattr(main, "backend_is_ready", fail)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        response = client.get("/ready")
        assert response.status_code == 500
        assert response.json() == {"detail": "Internal server error"}
        assert marker not in response.text
        assert client.get("/health").status_code == 200
    assert calls == ["checked"]
    failure, liveness = completion_records()
    assert failure["request_id"] == request_id(response)
    assert failure["status_code"] == 500 and failure["consumer_id"] is None
    assert liveness["status_code"] == 200
    assert marker not in json.dumps((failure, liveness))


def test_readiness_cancellation_propagates(monkeypatch, completion_records):
    def cancel():
        raise asyncio.CancelledError

    async def scenario():
        transport = httpx.ASGITransport(app=main.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            with pytest.raises(asyncio.CancelledError):
                await client.get("/ready")

    monkeypatch.setattr(main, "backend_is_ready", cancel)
    asyncio.run(scenario())
    (record,) = completion_records()
    assert record["path"] == "/ready" and record["status_code"] is None


def test_probes_ignore_invalid_key_while_query_stays_protected(auth_headers):
    with TestClient(main.app) as client:
        for path in ("/health", "/ready"):
            assert client.get(path, headers={"X-API-Key": "synthetic-invalid"}).status_code == 200
        assert client.post("/query", json=QUERY).status_code == 401
        result = client.post("/query", headers=auth_headers, json=QUERY)
    assert result.status_code == 200
    assert result.json() == {**QUERY, **backend.TRANSACTIONS["TXN001"]}


def test_probes_do_not_consume_or_reset_either_quota(monkeypatch, consumer_headers):
    limiter = SlidingWindowRateLimiter(RateLimitSettings(2, 3, 60), clock=lambda: 100.0)
    monkeypatch.setattr(main, "rate_limiter", limiter)

    def read_quotas():
        return tuple(limiter._global), {
            consumer: tuple(window) for consumer, window in limiter._consumers.items()
        }

    def assert_probes_leave_quotas_intact(client):
        before = read_quotas()
        for path in ("/health", "/ready") * 3:
            assert client.get(path).status_code == 200
        assert read_quotas() == before

    a = consumer_headers["consumer-a"]
    b = consumer_headers["consumer-b"]
    with TestClient(main.app) as client:
        assert_probes_leave_quotas_intact(client)
        for _ in range(2):
            assert client.post("/query", headers=a, json=QUERY).status_code == 200
        assert client.post("/query", headers=a, json=QUERY).status_code == 429
        assert_probes_leave_quotas_intact(client)
        assert client.post("/query", headers=b, json=QUERY).status_code == 200
        assert client.post("/query", headers=b, json=QUERY).status_code == 429
        assert_probes_leave_quotas_intact(client)
        assert client.post("/query", headers=b, json=QUERY).status_code == 429


@pytest.mark.parametrize("mode", ["delay", "error"])
def test_probes_ignore_query_simulation(monkeypatch, lookup_forbidden, mode):
    monkeypatch.setattr(main, "settings", replace(main.settings, simulation_mode=mode))
    with TestClient(main.app) as client:
        assert client.get("/health").json() == {"status": "healthy"}
        assert client.get("/ready").json() == {"status": "ready"}
        monkeypatch.setattr(backend, "TRANSACTIONS", {})
        assert client.get("/ready").status_code == 503


def test_probes_complete_while_query_waits(monkeypatch, auth_headers, completion_records):
    limiter = SlidingWindowRateLimiter(RateLimitSettings(2, 3, 60), clock=lambda: 100.0)
    monkeypatch.setattr(main, "rate_limiter", limiter)
    monkeypatch.setattr(main, "settings", replace(main.settings, timeout_seconds=5))

    async def scenario():
        waiting = asyncio.Event()
        release = asyncio.Event()

        async def lookup(identifier, **kwargs):
            waiting.set()
            await release.wait()
            return backend.TRANSACTIONS[identifier]

        monkeypatch.setattr(main, "lookup_transaction", lookup)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            async with asyncio.timeout(2):
                async with asyncio.TaskGroup() as tasks:
                    pending = tasks.create_task(client.post("/query", headers=auth_headers, json=QUERY))
                    await waiting.wait()
                    health = tasks.create_task(client.get("/health"))
                    ready = tasks.create_task(client.get("/ready"))
                    probes = await asyncio.gather(health, ready)
                    assert [response.status_code for response in probes] == [200, 200]
                    assert not pending.done()
                    assert list(limiter._global) == [100.0]
                    assert list(limiter._consumers["consumer-a"]) == [100.0]
                    release.set()
        assert pending.result().status_code == 200
        responses = [*probes, pending.result()]
        ids = [request_id(response) for response in responses]
        assert len(set(ids)) == 3
        records = completion_records()
        assert len(records) == 3
        assert {record["request_id"]: record["consumer_id"] for record in records} == {
            ids[0]: None, ids[1]: None, ids[2]: "consumer-a",
        }

    asyncio.run(scenario())


def test_operational_openapi_preserves_query_contract():
    with TestClient(main.app) as client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    document = response.json()
    schemas = document["components"]["schemas"]
    paths = document["paths"]

    for path, expected in (
        ("/health", {"200": ("HealthResponse", "healthy")}),
        ("/ready", {"200": ("ReadyResponse", "ready"), "503": ("NotReadyResponse", "not_ready")}),
    ):
        operation = paths[path]["get"]
        assert operation["description"]
        assert not (operation.get("security") or document.get("security"))
        for code, (name, value) in expected.items():
            result = operation["responses"][code]
            assert result["content"]["application/json"]["schema"]["$ref"].endswith(f"/{name}")
            assert result["headers"]["X-Request-ID"]["schema"] == {"type": "string", "format": "uuid"}
            assert schemas[name]["required"] == ["status"]
            assert schemas[name]["properties"]["status"]["const"] == value

    failure = paths["/ready"]["get"]["responses"]["500"]
    assert failure["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert failure["headers"]["X-Request-ID"]["schema"]["format"] == "uuid"
    query = paths["/query"]["post"]
    assert query["security"] == [{"APIKey": []}]
    assert set(query["responses"]) == {"200", "401", "404", "413", "422", "429", "500", "503"}
