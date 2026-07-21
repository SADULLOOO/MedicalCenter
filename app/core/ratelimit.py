"""Lightweight in-memory rate limiting as a FastAPI dependency.

A fixed-window-per-caller limiter. No external service (Redis) is required,
which keeps the deployment simple. Used on sensitive endpoints (auth, booking).
For a multi-process deployment, swap the in-memory store for Redis behind the
same interface.
"""
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core import errors


class RateLimiter:
    def __init__(self, times: int, seconds: int):
        self.times = times
        self.seconds = seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def __call__(self, request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        key = f"{client}:{request.url.path}"
        now = time.monotonic()
        window_start = now - self.seconds
        hits = self._hits[key]
        while hits and hits[0] <= window_start:
            hits.popleft()
        if len(hits) >= self.times:
            raise errors.AppError(
                "rate_limited", "Too many requests — please slow down.", status_code=429
            )
        hits.append(now)


# Sensitive-endpoint limiters.
auth_rate_limit = RateLimiter(times=10, seconds=60)
booking_rate_limit = RateLimiter(times=20, seconds=60)
