"""FastAPI dependency wiring: pull singletons out of app.state.container."""

from __future__ import annotations

from fastapi import Request

from bruce.core.di import Container


def get_container(request: Request) -> Container:
    return request.app.state.container
