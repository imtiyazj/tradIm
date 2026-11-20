"""
Local-only API auth.

The Mac app runs this server on 127.0.0.1 and starts it with a random
per-launch token in TRADIM_LOCAL_TOKEN, which it also hands to its own web
view. Every /api request must carry that token, so other programs on the Mac
and web pages open in a browser can reach the port but can't use the API.

The Host check rejects DNS-rebinding pages, where an attacker's domain
resolves to 127.0.0.1 so a browser treats this server as same-origin.
"""

import hmac
import logging
import os

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

LOCAL_TOKEN = os.environ.get("TRADIM_LOCAL_TOKEN", "")
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def auth_enabled() -> bool:
    return bool(LOCAL_TOKEN)


def _token_ok(request: Request) -> bool:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return False
    return hmac.compare_digest(header.split(" ", 1)[1].strip(), LOCAL_TOKEN)


class LocalAuthMiddleware(BaseHTTPMiddleware):
    """
    - Every request: Host must be loopback.
    - /api requests (except CORS preflight): bearer token must match.
    - /health and the dashboard's static files need no token.
    """

    async def dispatch(self, request: Request, call_next):
        host = request.headers.get("host", "").rsplit(":", 1)[0]
        if host not in ALLOWED_HOSTS:
            return JSONResponse({"detail": "Forbidden host."}, status_code=403)

        if (
            auth_enabled()
            and request.url.path.startswith("/api")
            and request.method != "OPTIONS"
            and not _token_ok(request)
        ):
            return JSONResponse({"detail": "Not authenticated."}, status_code=401)

        return await call_next(request)
