import asyncio
import json
from collections import Counter
from dataclasses import replace
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.services.backend import TRANSACTIONS
from app.config import RateLimitSettings
from app.core.middleware import request_logger
from app.core.rate_limit import SlidingWindowRateLimiter


A = "consumer-a"
B = "consumer-b"
QUERY = {"transaction_id": "TXN001"}
RATE_VARS = (
    "QUERY_RATE_LIMIT_PER_CONSUMER",
    "QUERY_RATE_LIMIT_GLOBAL",
    "QUERY_RATE_LIMIT_WINDOW_SECONDS",
)


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        assert seconds >= 0
        self.now += seconds


@pytest.fixture
def make_limiter(monkeypatch):
    def install(per_consumer=5, global_limit=8, window=60):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(
            RateLimitSettings(per_consumer, global_limit, window), clock=clock
        )
        monkeypatch.setattr(main, "rate_limiter", limiter)
        return limiter, clock

    return install


@pytest.fixture
def clean_environment(monkeypatch):
    for name in RATE_VARS:
        monkeypatch.delenv(name, raising=False)


def test_rate_limit_defaults_and_independent_overrides(clean_environment, monkeypatch):
    assert RateLimitSettings.from_environment() == RateLimitSettings(5, 8, 60)
    monkeypatch.setenv(RATE_VARS[0], "12")
    assert RateLimitSettings.from_environment() == RateLimitSettings(12, 8, 60)
    monkeypatch.setenv(RATE_VARS[1], "3")
    assert RateLimitSettings.from_environment() == RateLimitSettings(12, 3, 60)
    monkeypatch.setenv(RATE_VARS[2], "0.5")
    assert RateLimitSettings.from_environment() == RateLimitSettings(12, 3, 0.5)


@pytest.mark.parametrize("name", RATE_VARS[:2])
@pytest.mark.parametrize("invalid", ["", "invalid", "0", "-1", "1.5"])
def test_invalid_request_limits(clean_environment, monkeypatch, name, invalid):
    monkeypatch.setenv(name, invalid)
    with pytest.raises(ValueError, match=name):
        RateLimitSettings.from_environment()


@pytest.mark.parametrize("invalid", ["", "invalid", "0", "-1", "nan", "inf", "-inf"])
def test_invalid_window(clean_environment, monkeypatch, invalid):
    monkeypatch.setenv(RATE_VARS[2], invalid)
    with pytest.raises(ValueError, match=RATE_VARS[2]):
        RateLimitSettings.from_environment()


def test_exact_sliding_window_and_retry_rounding(make_limiter):
    limiter, clock = make_limiter(3, 10, 10)

    async def scenario():
        assert await limiter.admit(A) is None  # 100
        clock.advance(2)
        assert await limiter.admit(A) is None  # 102
        clock.advance(2)
        assert await limiter.admit(A) is None  # 104
        clock.advance(3.75)
        assert await limiter.admit(A) == 3  # 107.75, 2.25 seconds remaining
        clock.advance(2.125)
        assert await limiter.admit(A) == 1  # 109.875
        assert await limiter.admit(B) is None
        clock.advance(0.125)
        assert await limiter.admit(A) is None  # 110
        clock.advance(1)
        assert await limiter.admit(A) == 1  # 111
        clock.advance(1)
        assert await limiter.admit(A) is None  # 112
        assert list(limiter._consumers[A]) == [104, 110, 112]
        assert list(limiter._global) == [104, 109.875, 110, 112]

    asyncio.run(scenario())


def test_both_blocking_windows_use_longer_wait(make_limiter, consumer_headers):
    limiter, clock = make_limiter(1, 2, 10)
    with TestClient(main.app) as client:
        assert client.post("/query", headers=consumer_headers[A], json=QUERY).status_code == 200
        clock.advance(3)
        assert client.post("/query", headers=consumer_headers[B], json=QUERY).status_code == 200
        clock.advance(2.5)
        response = client.post("/query", headers=consumer_headers[B], json=QUERY)
        assert response.status_code == 429
        assert response.json() == {"detail": "Rate limit exceeded"}
        assert response.headers["Retry-After"] == "8"  # Consumer waits 7.5, global waits 4.5.
        assert list(limiter._global) == [100, 103]
        assert list(limiter._consumers[B]) == [103]


def test_default_consumer_and_global_rejections_preserve_quota(
    make_limiter, consumer_headers, monkeypatch, caplog
):
    limiter, clock = make_limiter()
    calls = []

    async def lookup(transaction_id, **kwargs):
        calls.append(transaction_id)
        return TRANSACTIONS[transaction_id]

    monkeypatch.setattr(main, "lookup_transaction", lookup)
    caplog.set_level("INFO", logger=request_logger.name)
    with TestClient(main.app) as client:
        for _ in range(5):
            response = client.post("/query", headers=consumer_headers[A], json=QUERY)
            assert response.status_code == 200
            assert "Retry-After" not in response.headers
        clock.advance(9.25)
        for _ in range(4):
            response = client.post("/query", headers=consumer_headers[A], json=QUERY)
            assert response.status_code == 429
            assert response.headers["Retry-After"] == "51"
        for _ in range(3):
            assert client.post("/query", headers=consumer_headers[B], json=QUERY).status_code == 200
        clock.advance(10.5)
        response = client.post("/query", headers=consumer_headers[B], json=QUERY)
        assert response.status_code == 429
        assert response.json() == {"detail": "Rate limit exceeded"}
        assert response.headers["Retry-After"] == "41"
        (request_id,) = response.headers.get_list("X-Request-ID")
        assert UUID(request_id).version == 4
        assert len(calls) == len(limiter._global) == 8
        assert len(limiter._consumers[A]) == 5
        assert len(limiter._consumers[B]) == 3
        clock.advance(40.25)
        for _ in range(2):
            assert client.post("/query", headers=consumer_headers[B], json=QUERY).status_code == 200
        assert client.post("/query", headers=consumer_headers[B], json=QUERY).status_code == 429

    records = [
        json.loads(record.getMessage())
        for record in caplog.records if record.name == request_logger.name
    ]
    (rejection,) = [record for record in records if record["request_id"] == request_id]
    assert rejection["status_code"] == 429
    assert rejection["consumer_id"] == B
    assert rejection["method"] == "POST" and rejection["path"] == "/query"
    assert rejection["duration_ms"] >= 0
    assert all(headers["X-API-Key"] not in json.dumps(records) for headers in consumer_headers.values())


def test_limiter_state_is_independent_bounded_and_restricts_identities(make_limiter):
    limiter, clock = make_limiter(2, 3, 10)
    other = SlidingWindowRateLimiter(RateLimitSettings(2, 3, 10), clock=clock)

    async def scenario():
        for _ in range(20):
            assert await limiter.admit(A) is None
            assert await limiter.admit(A) is None
            assert await limiter.admit(B) is None
            for _ in range(5):
                assert await limiter.admit(A) == 10
                assert await limiter.admit(B) == 10
            assert len(limiter._global) == 3
            assert {name: len(window) for name, window in limiter._consumers.items()} == {A: 2, B: 1}
            with pytest.raises(KeyError):
                await limiter.admit("unknown")
            assert set(limiter._consumers) == {A, B}
            clock.advance(10)
        assert not other._global
        assert await other.admit(A) is None

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("per_consumer", "global_limit", "identities", "allowed"),
    [(5, 100, [A] * 20, 5), (100, 8, [A, B] * 10, 8)],
    ids=["consumer-contention", "global-contention"],
)
def test_concurrent_admissions_under_lock_contention(
    make_limiter, per_consumer, global_limit, identities, allowed
):
    limiter, _ = make_limiter(per_consumer, global_limit)

    async def scenario():
        queued = asyncio.Event()
        started = 0

        async def submit(identity):
            nonlocal started
            started += 1
            if started == len(identities):
                queued.set()
            return await limiter.admit(identity)

        async with asyncio.timeout(2):
            async with asyncio.TaskGroup() as group:
                async with limiter._lock:
                    tasks = [group.create_task(submit(identity)) for identity in identities]
                    await queued.wait()
                    assert all(not task.done() for task in tasks)
                    assert not limiter._global

        admitted = Counter(
            identity for identity, task in zip(identities, tasks) if task.result() is None
        )
        rejected = Counter(identities) - admitted
        assert sum(admitted.values()) == len(limiter._global) == allowed
        assert sum(rejected.values()) == len(identities) - allowed
        for identity in (A, B):
            assert len(limiter._consumers[identity]) == admitted[identity]
        print(f"limits={per_consumer}/{global_limit} admitted={dict(admitted)} rejected={dict(rejected)}")

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("success", 200), ("missing-transaction", 404), ("backend-failure", 500),
        ("response-validation", 500), ("deadline", 503),
    ],
)
def test_admitted_outcomes_consume_quota(make_limiter, auth_headers, monkeypatch, case, status):
    limiter, _ = make_limiter(1, 2)
    calls = []
    transaction_id = "TXN999" if case == "missing-transaction" else "TXN001"

    async def lookup(identifier, **kwargs):
        calls.append(identifier)
        if case == "backend-failure":
            raise RuntimeError("Synthetic failure")
        if case == "response-validation":
            return {**TRANSACTIONS[identifier], "status": "INVALID"}
        if case == "deadline":
            await asyncio.Event().wait()
        return TRANSACTIONS.get(identifier)

    monkeypatch.setattr(main, "lookup_transaction", lookup)
    monkeypatch.setattr(main, "settings", replace(main.settings, timeout_seconds=0.02))
    with TestClient(main.app, headers=auth_headers, raise_server_exceptions=False) as client:
        assert client.post("/query", json={"transaction_id": transaction_id}).status_code == status
        assert client.post("/query", json=QUERY).status_code == 429
    assert calls == [transaction_id]
    assert len(limiter._consumers[A]) == len(limiter._global) == 1


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("missing-key", 401), ("invalid-key", 401), ("invalid-model", 422),
        ("malformed", 422), ("oversized", 413), ("/docs", 200), ("/redoc", 200),
        ("/openapi.json", 200), ("/unmatched", 404),
    ],
)
def test_non_admitted_requests_do_not_consume_quota(
    make_limiter, auth_headers, monkeypatch, case, status
):
    limiter, _ = make_limiter(1, 1)
    calls = []

    async def lookup(identifier, **kwargs):
        calls.append(identifier)
        return TRANSACTIONS[identifier]

    monkeypatch.setattr(main, "lookup_transaction", lookup)
    with TestClient(main.app) as client:
        if case.startswith("/"):
            response = client.get(case, headers=auth_headers)
        elif case == "missing-key":
            response = client.post("/query", json=QUERY)
        elif case == "invalid-key":
            response = client.post("/query", json=QUERY, headers={"X-API-Key": "synthetic-invalid"})
        elif case == "invalid-model":
            response = client.post("/query", json={"transaction_id": 123}, headers=auth_headers)
        else:
            headers = {**auth_headers, "Content-Type": "application/json"}
            content = b"{" if case == "malformed" else b" " * 4097
            response = client.post("/query", content=content, headers=headers)
        assert response.status_code == status
        assert not limiter._global and not calls
        assert client.post("/query", json=QUERY, headers=auth_headers).status_code == 200
        assert client.post("/query", json=QUERY, headers=auth_headers).status_code == 429
    assert calls == ["TXN001"]


def test_backend_waits_overlap_and_excess_is_rejected_without_waiting(
    make_limiter, consumer_headers, monkeypatch
):
    make_limiter(2, 3)

    async def scenario():
        calls = []
        all_waiting = asyncio.Event()
        release = asyncio.Event()

        async def lookup(identifier, **kwargs):
            calls.append(identifier)
            if len(calls) == 3:
                all_waiting.set()
            await release.wait()
            return TRANSACTIONS[identifier]

        monkeypatch.setattr(main, "lookup_transaction", lookup)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            async with asyncio.timeout(2):
                async with asyncio.TaskGroup() as group:
                    admitted = [
                        group.create_task(client.post("/query", json=QUERY, headers=consumer_headers[identity]))
                        for identity in (A, A, B)
                    ]
                    await all_waiting.wait()
                    assert all(not task.done() for task in admitted)
                    rejected = await client.post("/query", json=QUERY, headers=consumer_headers[B])
                    assert rejected.status_code == 429
                    assert len(calls) == 3
                    release.set()
        assert [task.result().status_code for task in admitted] == [200, 200, 200]
        assert len(calls) == 3

    asyncio.run(scenario())


def test_cancellation_while_waiting_for_admission_does_not_charge_quota(
    make_limiter, auth_headers, monkeypatch
):
    limiter, _ = make_limiter(1, 1)
    original_admit = limiter.admit

    async def scenario():
        waiting = asyncio.Event()
        calls = []

        async def observed_admit(identity):
            waiting.set()
            return await original_admit(identity)

        async def lookup(identifier, **kwargs):
            calls.append(identifier)
            return TRANSACTIONS[identifier]

        monkeypatch.setattr(limiter, "admit", observed_admit)
        monkeypatch.setattr(main, "lookup_transaction", lookup)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=auth_headers) as client:
            async with asyncio.timeout(2):
                async with asyncio.TaskGroup() as group:
                    async with limiter._lock:
                        pending = group.create_task(client.post("/query", json=QUERY))
                        await waiting.wait()
                        assert not pending.done()
                        pending.cancel()
                        with pytest.raises(asyncio.CancelledError):
                            await pending
                        assert not limiter._global and not limiter._consumers[A] and not calls
                assert (await client.post("/query", json=QUERY)).status_code == 200
                assert (await client.post("/query", json=QUERY)).status_code == 429
        assert calls == ["TXN001"]
        assert not limiter._lock.locked()

    asyncio.run(scenario())


def test_cancellation_after_admission_keeps_quota(make_limiter, auth_headers, monkeypatch):
    limiter, _ = make_limiter(1, 1)

    async def scenario():
        backend_started = asyncio.Event()
        backend_cleaned_up = asyncio.Event()
        original_tasks = asyncio.all_tasks()

        async def lookup(*args, **kwargs):
            assert not backend_started.is_set()
            backend_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                backend_cleaned_up.set()

        monkeypatch.setattr(main, "lookup_transaction", lookup)
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=auth_headers) as client:
            async with asyncio.timeout(2):
                async with asyncio.TaskGroup() as group:
                    admitted = group.create_task(client.post("/query", json=QUERY))
                    await backend_started.wait()
                    assert len(limiter._global) == len(limiter._consumers[A]) == 1
                    admitted.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await admitted
                assert (await client.post("/query", json=QUERY)).status_code == 429
        assert backend_cleaned_up.is_set()
        assert asyncio.all_tasks() == original_tasks
        assert not limiter._lock.locked()

    asyncio.run(scenario())
