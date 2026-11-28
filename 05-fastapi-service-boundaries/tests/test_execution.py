import asyncio
import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.backend import TRANSACTIONS
from app.config import QuerySettings
from app.core.middleware import request_logger
from app.models.schemas import QueryRequest


QUERY = {"transaction_id": "TXN001"}
TIMEOUT_ERROR = {"detail": "Backend execution timed out"}
INTERNAL_ERROR = {"detail": "Internal server error"}


@pytest.fixture
def clean_query_env(monkeypatch):
    for name in ("QUERY_TIMEOUT_SECONDS", "QUERY_SIMULATION_MODE", "QUERY_SIMULATION_DELAY_SECONDS"):
        monkeypatch.delenv(name, raising=False)


def test_default_configuration(clean_query_env):
    assert QuerySettings.from_environment() == QuerySettings(5, "normal", 6)
    assert set(QueryRequest.model_fields) == {"transaction_id"}


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("QUERY_TIMEOUT_SECONDS", ["", "word", "0", "-1", "nan", "inf", "-inf"]),
        ("QUERY_SIMULATION_DELAY_SECONDS", ["", "word", "-1", "nan", "inf", "-inf"]),
        ("QUERY_SIMULATION_MODE", ["", "random"]),
    ],
)
def test_invalid_configuration(clean_query_env, monkeypatch, name, values):
    for value in values:
        monkeypatch.setenv(name, value)
        with pytest.raises(ValueError, match=name):
            QuerySettings.from_environment()


@pytest.mark.parametrize(
    ("mode", "delay", "status", "error"),
    [
        ("normal", "1", 200, None),
        ("delay", "0", 200, None),
        ("delay", "1", 503, TIMEOUT_ERROR),
        ("error", "1", 500, INTERNAL_ERROR),
    ],
)
def test_startup_simulation_modes(clean_query_env, monkeypatch, auth_headers, mode, delay, status, error):
    monkeypatch.setenv("QUERY_SIMULATION_MODE", mode)
    monkeypatch.setenv("QUERY_SIMULATION_DELAY_SECONDS", delay)
    monkeypatch.setenv("QUERY_TIMEOUT_SECONDS", "0.02" if status == 503 else "2")
    monkeypatch.setattr(main, "settings", QuerySettings.from_environment())
    # Changing the environment after initialization does not change the application settings.
    monkeypatch.setenv("QUERY_SIMULATION_MODE", "invalid")

    with TestClient(main.app, headers=auth_headers, raise_server_exceptions=False) as client:
        response = client.post("/query", json=QUERY)
    assert response.status_code == status
    assert response.json() == (error or {**QUERY, **TRANSACTIONS["TXN001"]})
    if status == 503:
        assert "retry-after" not in response.headers


def test_deadline_cancels_and_awaits_backend_cleanup_without_retry(monkeypatch, auth_headers):
    monkeypatch.setattr(main, "settings", replace(main.settings, timeout_seconds=0.02))

    async def scenario():
        events = []
        release = asyncio.Event()
        request_task = asyncio.current_task()
        original_tasks = asyncio.all_tasks()

        async def waiting_lookup(_, **_simulation):
            assert asyncio.current_task() is request_task
            events.append("started")
            try:
                await release.wait()
            except asyncio.CancelledError:
                events.append("cancelled")
                raise
            finally:
                await asyncio.sleep(0)
                events.append("cleaned up")
            events.append("completed")

        monkeypatch.setattr(main, "lookup_transaction", waiting_lookup)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=auth_headers) as client:
            async with asyncio.timeout(2):
                response = await client.post("/query", json=QUERY)
            assert response.status_code == 503
            assert response.json() == TIMEOUT_ERROR
            assert "retry-after" not in response.headers
            release.set()
            await asyncio.sleep(0)
            assert events == ["started", "cancelled", "cleaned up"]
            assert asyncio.all_tasks() == original_tasks

    asyncio.run(scenario())


def test_external_cancellation_propagates(monkeypatch, auth_headers, caplog):
    monkeypatch.setattr(main, "settings", replace(main.settings, timeout_seconds=5))
    caplog.set_level("INFO", logger=request_logger.name)

    async def scenario():
        started = asyncio.Event()
        cleaned_up = asyncio.Event()

        async def waiting_lookup(_, **_simulation):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned_up.set()

        monkeypatch.setattr(main, "lookup_transaction", waiting_lookup)
        transport = httpx.ASGITransport(app=main.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=auth_headers) as client:
            async with asyncio.timeout(2):
                async with asyncio.TaskGroup() as tasks:
                    request = tasks.create_task(client.post("/query", json=QUERY))
                    await started.wait()
                    request.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await request
        assert cleaned_up.is_set()

    asyncio.run(scenario())
    (record,) = [json.loads(log.getMessage()) for log in caplog.records if log.name == request_logger.name]
    assert record["status_code"] is None
    assert record["consumer_id"] == "consumer-a"


@pytest.mark.parametrize("failure", [RuntimeError, TimeoutError])
def test_unexpected_backend_failure_is_sanitized_without_retry(monkeypatch, auth_headers, failure):
    internal_message = "synthetic internal secret marker"
    calls = []

    async def failing_lookup(transaction_id, **_simulation):
        calls.append(transaction_id)
        raise failure(internal_message)

    monkeypatch.setattr(main, "settings", replace(main.settings, timeout_seconds=2))
    monkeypatch.setattr(main, "lookup_transaction", failing_lookup)
    with TestClient(main.app, headers=auth_headers, raise_server_exceptions=False) as client:
        response = client.post("/query", json=QUERY)

    assert response.status_code == 500
    assert response.json() == INTERNAL_ERROR
    assert internal_message not in response.text
    assert calls == ["TXN001"]


def test_three_requests_overlap_backend_waits(monkeypatch, auth_headers):
    monkeypatch.setattr(main, "settings", replace(main.settings, timeout_seconds=5))

    async def scenario():
        identifiers = {"TXN001", "TXN002", "TXN003"}
        reached = set()
        all_waiting = asyncio.Event()
        release = asyncio.Event()

        async def waiting_lookup(transaction_id, **_simulation):
            reached.add(transaction_id)
            if reached == identifiers:
                all_waiting.set()
            await release.wait()
            return TRANSACTIONS[transaction_id]

        monkeypatch.setattr(main, "lookup_transaction", waiting_lookup)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=auth_headers) as client:
            async with asyncio.timeout(2):
                async with asyncio.TaskGroup() as tasks:
                    requests = {
                        identifier: tasks.create_task(
                            client.post("/query", json={"transaction_id": identifier})
                        )
                        for identifier in identifiers
                    }
                    await all_waiting.wait()
                    assert all(not request.done() for request in requests.values())
                    release.set()
        for identifier, request in requests.items():
            response = request.result()
            assert response.status_code == 200
            assert response.json() == {"transaction_id": identifier, **TRANSACTIONS[identifier]}

    asyncio.run(scenario())
