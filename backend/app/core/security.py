"""HTTP-layer security middleware.

- `SecurityHeadersMiddleware` sets a conservative security-header baseline on
  every response: HSTS (on TLS), X-Content-Type-Options, X-Frame-Options,
  Referrer-Policy, Cross-Origin-Opener-Policy, Permissions-Policy, and a
  default Content-Security-Policy. The values are static and appropriate for
  a JSON API that is not expected to be framed or to serve HTML.
- `RateLimitMiddleware` is a simple in-process fixed-window limiter keyed by
  `(client_ip, bucket)`. Default bucket is the request path prefix. For a
  distributed deployment swap this for a Redis-backed limiter; the interface
  stays the same.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


_DEFAULT_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
    "Content-Security-Policy": (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    ),
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline security headers to every response."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        for k, v in _DEFAULT_HEADERS.items():
            response.headers.setdefault(k, v)
        if request.url.scheme == "https":
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Fixed-window per-IP rate limit.

    `limits` maps path-prefix → (max_requests, window_seconds). Requests to
    paths not matching any prefix are unthrottled.
    """

    def __init__(
        self,
        app,
        limits: dict[str, tuple[int, float]],
        *,
        trust_forwarded_for: bool = False,
    ) -> None:
        super().__init__(app)
        # Sort prefixes longest-first so the most specific one wins.
        self._limits = sorted(limits.items(), key=lambda kv: -len(kv[0]))
        self._trust_xff = trust_forwarded_for
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        matched: tuple[str, tuple[int, float]] | None = None
        for prefix, lim in self._limits:
            if path.startswith(prefix):
                matched = (prefix, lim)
                break
        if matched is None:
            return await call_next(request)

        max_req, window = matched[1]
        client_ip = self._client_ip(request)
        key = (client_ip, matched[0])
        now = time.monotonic()
        q = self._buckets[key]
        cutoff = now - window
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= max_req:
            retry_after = max(1, int(window - (now - q[0])))
            return JSONResponse(
                status_code=429,
                content={
                    "detail": {
                        "code": "rate_limited",
                        "message": "too many requests",
                        "retryAfter": retry_after,
                    }
                },
                headers={"Retry-After": str(retry_after)},
            )
        q.append(now)
        return await call_next(request)

    def _client_ip(self, request: Request) -> str:
        if self._trust_xff:
            xff = request.headers.get("x-forwarded-for")
            if xff:
                return xff.split(",", 1)[0].strip()
        client = request.client
        return client.host if client else "unknown"
