import asyncio
from collections import deque
from collections.abc import Callable
from math import ceil
from time import monotonic

from ..config import RateLimitSettings


class SlidingWindowRateLimiter:
    def __init__(
        self, settings: RateLimitSettings, *, clock: Callable[[], float] = monotonic
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._lock = asyncio.Lock()
        self._consumers: dict[str, deque[float]] = {"consumer-a": deque(), "consumer-b": deque()}
        self._global: deque[float] = deque()

    def _purge_expired(self, timestamps: deque[float], now: float) -> None:
        while timestamps and now - timestamps[0] >= self._settings.window_seconds:
            timestamps.popleft()

    async def admit(self, consumer_id: str) -> int | None:
        """Return None on admission, or the positive Retry-After delay on rejection."""
        async with self._lock:
            consumer = self._consumers[consumer_id]
            now = self._clock()
            self._purge_expired(consumer, now)
            self._purge_expired(self._global, now)

            consumer_full = len(consumer) >= self._settings.per_consumer
            global_full = len(self._global) >= self._settings.global_limit
            if consumer_full or global_full:
                window = self._settings.window_seconds
                consumer_wait = window - (now - consumer[0]) if consumer_full else 0
                global_wait = window - (now - self._global[0]) if global_full else 0
                return max(1, ceil(max(consumer_wait, global_wait)))

            consumer.append(now)
            self._global.append(now)
            return None
