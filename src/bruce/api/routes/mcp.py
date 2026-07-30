"""Dynamic MCP server management — add/remove/enable/disable/PATCH a
server's trust level at runtime, no restart. Each mutation writes the DB
row (`mcp/store.py`) and immediately calls `connect`/`disconnect` on
`container.mcp_client_manager` so the change takes live effect — that
pairing is what makes this "dynamic" rather than config-file-plus-restart.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException

from bruce.api.deps import get_container
from bruce.api.schemas import MCPServerIn, MCPServerOut, MCPServerPatch
from bruce.automation.safety import SafetyLevel
from bruce.core.di import Container
from bruce.mcp import store
from bruce.mcp.client_manager import MCPClientManager, connect_row
from bruce.mcp.models import McpServer

router = APIRouter()


def _to_out(row: McpServer, manager: MCPClientManager) -> dict:
    return {
        "name": row.name,
        "transport": row.transport,
        "command": row.command,
        "args": json.loads(row.args_json) if row.args_json else [],
        "env": json.loads(row.env_json) if row.env_json else None,
        "url": row.url,
        "default_safety_level": row.default_safety_level,
        "enabled": row.enabled,
        "connected": manager.is_connected(row.name),
        "source": row.source,
        "created_at": row.created_at.isoformat(),
    }


def _validate_transport(body: MCPServerIn) -> None:
    if body.transport not in ("stdio", "http"):
        raise HTTPException(
            400, f"invalid transport: {body.transport!r}; must be 'stdio' or 'http'"
        )
    if body.transport == "stdio" and not body.command:
        raise HTTPException(400, "stdio transport requires 'command'")
    if body.transport == "http" and not body.url:
        raise HTTPException(400, "http transport requires 'url'")


@router.get("/mcp/servers", response_model=list[MCPServerOut])
async def list_servers(container: Container = Depends(get_container)) -> list[dict]:
    rows = store.list_servers(container.sqlite)
    return [_to_out(row, container.mcp_client_manager) for row in rows]


@router.post("/mcp/servers", response_model=MCPServerOut, status_code=201)
async def add_server(body: MCPServerIn, container: Container = Depends(get_container)) -> dict:
    _validate_transport(body)
    if any(r.name == body.name for r in store.list_servers(container.sqlite)):
        raise HTTPException(409, f"MCP server {body.name!r} already exists")

    try:
        row = store.add_server(
            container.sqlite,
            name=body.name,
            transport=body.transport,
            command=body.command,
            args=body.args,
            env=body.env,
            url=body.url,
            default_safety_level=body.default_safety_level,
            enabled=body.enabled,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    if row.enabled:
        await connect_row(container.mcp_client_manager, row)
    return _to_out(row, container.mcp_client_manager)


@router.post("/mcp/servers/{name}/enable", response_model=MCPServerOut)
async def enable_server(name: str, container: Container = Depends(get_container)) -> dict:
    try:
        row = store.set_enabled(container.sqlite, name, True)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    await connect_row(container.mcp_client_manager, row)
    return _to_out(row, container.mcp_client_manager)


@router.post("/mcp/servers/{name}/disable", response_model=MCPServerOut)
async def disable_server(name: str, container: Container = Depends(get_container)) -> dict:
    try:
        row = store.set_enabled(container.sqlite, name, False)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    await container.mcp_client_manager.disconnect(name)
    return _to_out(row, container.mcp_client_manager)


@router.patch("/mcp/servers/{name}", response_model=MCPServerOut)
async def patch_server(
    name: str, body: MCPServerPatch, container: Container = Depends(get_container)
) -> dict:
    if body.default_safety_level not in SafetyLevel.__members__:
        raise HTTPException(
            400,
            f"invalid default_safety_level {body.default_safety_level!r}; "
            f"must be one of {list(SafetyLevel.__members__)}",
        )
    try:
        row = store.set_safety_level(container.sqlite, name, body.default_safety_level)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc

    # Take effect immediately: the live connection's cached safety level
    # only updates on (re)connect, not retroactively.
    if container.mcp_client_manager.is_connected(name) and row.enabled:
        await connect_row(container.mcp_client_manager, row)
    return _to_out(row, container.mcp_client_manager)


@router.delete("/mcp/servers/{name}", status_code=204)
async def remove_server(name: str, container: Container = Depends(get_container)) -> None:
    try:
        store.remove_server(container.sqlite, name)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    await container.mcp_client_manager.disconnect(name)
