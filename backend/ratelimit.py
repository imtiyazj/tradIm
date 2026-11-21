"""
Shared request pacing for third-party APIs, plus a small parallel-map helper.

Lookups now run in parallel threads, so per-call politeness isn't enough:
every Finnhub request in the process goes through one limiter. The free tier
allows 60 calls/minute; FINNHUB_CALLS_PER_MINUTE raises it on a paid plan.
"""

import os
import threading
from collections import deque
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, TypeVar

T = TypeVar("T")
R = TypeVar("R")


class RateLimiter:
    """Thread-safe sliding window: at most `per_minute` calls in any 60
    seconds. Bursts go through immediately until the window is full."""

    def __init__(self, per_minute: int):
        self._limit = per_minute
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                while self._calls and now - self._calls[0] >= 60:
                    self._calls.popleft()
                if len(self._calls) < self._limit:
                    self._calls.append(now)
                    return
                delay = 60 - (now - self._calls[0])
            time.sleep(delay)


finnhub = RateLimiter(int(os.environ.get("FINNHUB_CALLS_PER_MINUTE", "55")))


def parallel_map(func: Callable[[T], R], items: Iterable[T], workers: int = 8) -> list[R]:
    """`[func(x) for x in items]` on a thread pool, results in input order.
    `func` must handle its own errors."""
    items = list(items)
    if len(items) <= 1:
        return [func(x) for x in items]
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return list(pool.map(func, items))
