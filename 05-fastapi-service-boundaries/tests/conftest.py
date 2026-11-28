from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from app.config import RateLimitSettings
from app.core.rate_limit import SlidingWindowRateLimiter


_consumer_a_key = token_urlsafe(32)
_consumer_b_key = token_urlsafe(32)
with pytest.MonkeyPatch.context() as startup_env:
    startup_env.setenv("QUERY_API_KEY_CONSUMER_A", _consumer_a_key)
    startup_env.setenv("QUERY_API_KEY_CONSUMER_B", _consumer_b_key)
    for name in (
        "QUERY_TIMEOUT_SECONDS",
        "QUERY_SIMULATION_MODE",
        "QUERY_SIMULATION_DELAY_SECONDS",
        "QUERY_RATE_LIMIT_PER_CONSUMER",
        "QUERY_RATE_LIMIT_GLOBAL",
        "QUERY_RATE_LIMIT_WINDOW_SECONDS",
    ):
        startup_env.delenv(name, raising=False)
    from app import main
    _startup_rate_settings = RateLimitSettings.from_environment()


@pytest.fixture(autouse=True)
def isolated_limiter(monkeypatch):
    monkeypatch.setattr(main, "rate_limiter", SlidingWindowRateLimiter(_startup_rate_settings))


@pytest.fixture
def consumer_headers():
    return {
        "consumer-a": {"X-API-Key": _consumer_a_key},
        "consumer-b": {"X-API-Key": _consumer_b_key},
    }


@pytest.fixture
def auth_headers(consumer_headers):
    return consumer_headers["consumer-a"]


@pytest.fixture
def client(auth_headers):
    with TestClient(main.app, headers=auth_headers) as http_client:
        yield http_client
