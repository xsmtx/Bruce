"""API token auth: a single shared bearer token, off by default.

When `settings.server.api_token` is unset, every route stays open (today's
loopback-only dev workflow is unaffected). Once set, HTTP routes require it
via `require_token`; WebSocket routes check it manually before `accept()`
since browsers can't set custom headers on the WS handshake.
"""

from __future__ import annotations

import secrets

from fastapi import HTTPException, Request

from bruce.core.config import get_settings


async def require_token(request: Request) -> None:
    token = get_settings().server.api_token
    if token is None:
        return
    header = request.headers.get("authorization", "")
    provided = header.removeprefix("Bearer ").strip()
    if not provided or not secrets.compare_digest(provided, token):
        raise HTTPException(status_code=401, detail="Invalid or missing API token")
