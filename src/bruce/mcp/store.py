"""Persistence for configured MCP servers.

Plain functions taking a `SqliteStore`, mirroring `ai/personality.py`'s
`seed_traits` (idempotent seed-from-config) and
`automation/pending_actions.py`'s query style — not a stateful class.
Deliberately holds no live MCP connection state; that's `mcp/client_manager.py`'s
job. Callers (the plugin's `on_load()`, the API routes) coordinate between
the two: read/write rows here, then tell the connection manager to connect/
disconnect based on what changed.
"""

from __future__ import annotations

import json

from bruce.automation.safety import SafetyLevel
from bruce.core.config import MCPServerConfig
from bruce.mcp.models import McpServer
from bruce.memory.store import SqliteStore


def validate_name(name: str) -> None:
    if "__" in name:
        raise ValueError(
            f"MCP server name {name!r} must not contain '__' (used as the tool-name separator)"
        )


def validate_safety_level(level: str) -> None:
    if level not in SafetyLevel.__members__:
        raise ValueError(
            f"invalid default_safety_level {level!r}; "
            f"must be one of {list(SafetyLevel.__members__)}"
        )


def seed_from_config(sqlite: SqliteStore, servers: list[MCPServerConfig]) -> None:
    with sqlite.session() as db:
        existing = {row.name for row in db.query(McpServer).all()}
        for server in servers:
            if server.name in existing:
                continue
            validate_name(server.name)
            validate_safety_level(server.default_safety_level)
            db.add(
                McpServer(
                    name=server.name,
                    transport=server.transport,
                    command=server.command,
                    args_json=json.dumps(server.args),
                    env_json=json.dumps(server.env) if server.env is not None else None,
                    url=server.url,
                    default_safety_level=server.default_safety_level,
                    enabled=True,
                    source="seed",
                )
            )


def list_servers(sqlite: SqliteStore) -> list[McpServer]:
    with sqlite.session() as db:
        return db.query(McpServer).order_by(McpServer.name).all()


def add_server(
    sqlite: SqliteStore,
    *,
    name: str,
    transport: str,
    command: str | None = None,
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
    url: str | None = None,
    default_safety_level: str = "HIGH",
    enabled: bool = True,
) -> McpServer:
    validate_name(name)
    validate_safety_level(default_safety_level)
    with sqlite.session() as db:
        if db.get(McpServer, name) is not None:
            raise ValueError(f"MCP server {name!r} already exists")
        row = McpServer(
            name=name,
            transport=transport,
            command=command,
            args_json=json.dumps(args or []),
            env_json=json.dumps(env) if env is not None else None,
            url=url,
            default_safety_level=default_safety_level,
            enabled=enabled,
            source="api",
        )
        db.add(row)
        db.flush()
        return row


def set_enabled(sqlite: SqliteStore, name: str, enabled: bool) -> McpServer:
    with sqlite.session() as db:
        row = db.get(McpServer, name)
        if row is None:
            raise ValueError(f"No such MCP server: {name}")
        row.enabled = enabled
        db.flush()
        return row


def set_safety_level(sqlite: SqliteStore, name: str, level: str) -> McpServer:
    validate_safety_level(level)
    with sqlite.session() as db:
        row = db.get(McpServer, name)
        if row is None:
            raise ValueError(f"No such MCP server: {name}")
        row.default_safety_level = level
        db.flush()
        return row


def remove_server(sqlite: SqliteStore, name: str) -> None:
    with sqlite.session() as db:
        row = db.get(McpServer, name)
        if row is None:
            raise ValueError(f"No such MCP server: {name}")
        db.delete(row)
