import math
import os
from dataclasses import dataclass, field


def read_api_key(name: str) -> bytes:
    value = os.getenv(name)
    if not value or not value.strip():
        raise ValueError(f"{name} must contain a non-blank API key")
    try:
        return value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{name} must contain a UTF-8 encodable API key") from None


@dataclass(frozen=True)
class ConsumerCredentials:
    consumer_a: bytes = field(repr=False)
    consumer_b: bytes = field(repr=False)

    @classmethod
    def from_environment(cls) -> "ConsumerCredentials":
        consumer_a = read_api_key("QUERY_API_KEY_CONSUMER_A")
        consumer_b = read_api_key("QUERY_API_KEY_CONSUMER_B")
        if consumer_a == consumer_b:
            raise ValueError("QUERY_API_KEY_CONSUMER_A and QUERY_API_KEY_CONSUMER_B must differ")
        return cls(consumer_a, consumer_b)


def read_seconds(name: str, default: str, *, allow_zero: bool = False) -> float:
    allowed = "non-negative" if allow_zero else "positive"
    error = f"{name} must be a finite, {allowed} number"
    try:
        seconds = float(os.getenv(name, default))
    except ValueError:
        raise ValueError(error) from None
    if not math.isfinite(seconds) or seconds < 0 or (seconds == 0 and not allow_zero):
        raise ValueError(error)
    return seconds


def read_request_limit(name: str, default: str) -> int:
    error = f"{name} must be a positive integer"
    try:
        limit = int(os.getenv(name, default))
    except ValueError:
        raise ValueError(error) from None
    if limit <= 0:
        raise ValueError(error)
    return limit


@dataclass(frozen=True)
class RateLimitSettings:
    per_consumer: int
    global_limit: int
    window_seconds: float

    @classmethod
    def from_environment(cls) -> "RateLimitSettings":
        return cls(
            per_consumer=read_request_limit("QUERY_RATE_LIMIT_PER_CONSUMER", "5"),
            global_limit=read_request_limit("QUERY_RATE_LIMIT_GLOBAL", "8"),
            window_seconds=read_seconds("QUERY_RATE_LIMIT_WINDOW_SECONDS", "60"),
        )


@dataclass(frozen=True)
class QuerySettings:
    timeout_seconds: float
    simulation_mode: str
    simulation_delay_seconds: float

    @classmethod
    def from_environment(cls) -> "QuerySettings":
        mode = os.getenv("QUERY_SIMULATION_MODE", "normal")
        if mode not in {"normal", "delay", "error"}:
            raise ValueError("QUERY_SIMULATION_MODE must be normal, delay or error")
        return cls(
            timeout_seconds=read_seconds("QUERY_TIMEOUT_SECONDS", "5"),
            simulation_mode=mode,
            simulation_delay_seconds=read_seconds(
                "QUERY_SIMULATION_DELAY_SECONDS", "6", allow_zero=True
            ),
        )
