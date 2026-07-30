from __future__ import annotations

import pytest

from bruce.core.config import MCPServerConfig
from bruce.mcp import store


def test_seed_from_config_is_idempotent(sqlite_store):
    servers = [MCPServerConfig(name="srv1", transport="stdio", command="python", args=["x.py"])]

    store.seed_from_config(sqlite_store, servers)
    store.seed_from_config(sqlite_store, servers)

    rows = store.list_servers(sqlite_store)
    assert len(rows) == 1
    assert rows[0].source == "seed"
    assert rows[0].enabled is True


def test_seed_from_config_does_not_overwrite_a_since_modified_row(sqlite_store):
    servers = [MCPServerConfig(name="srv1", transport="stdio", command="python")]
    store.seed_from_config(sqlite_store, servers)
    store.set_enabled(sqlite_store, "srv1", False)

    store.seed_from_config(sqlite_store, servers)  # re-seeding shouldn't reset it

    row = store.list_servers(sqlite_store)[0]
    assert row.enabled is False


def test_add_list_roundtrip(sqlite_store):
    row = store.add_server(
        sqlite_store,
        name="srv2",
        transport="http",
        url="http://example.com/mcp",
        default_safety_level="READ_ONLY",
    )
    assert row.name == "srv2"
    assert row.source == "api"

    rows = store.list_servers(sqlite_store)
    assert [r.name for r in rows] == ["srv2"]


def test_add_duplicate_name_raises_value_error(sqlite_store):
    store.add_server(sqlite_store, name="srv1", transport="http", url="http://x")
    with pytest.raises(ValueError, match="already exists"):
        store.add_server(sqlite_store, name="srv1", transport="http", url="http://x")


def test_add_name_with_double_underscore_raises(sqlite_store):
    with pytest.raises(ValueError, match="__"):
        store.add_server(sqlite_store, name="bad__name", transport="http", url="http://x")


def test_add_invalid_safety_level_raises(sqlite_store):
    with pytest.raises(ValueError, match="default_safety_level"):
        store.add_server(
            sqlite_store, name="srv1", transport="http", url="http://x", default_safety_level="NOPE"
        )


def test_set_enabled_roundtrip(sqlite_store):
    store.add_server(sqlite_store, name="srv1", transport="http", url="http://x")

    row = store.set_enabled(sqlite_store, "srv1", False)
    assert row.enabled is False
    assert store.list_servers(sqlite_store)[0].enabled is False

    row = store.set_enabled(sqlite_store, "srv1", True)
    assert row.enabled is True


def test_set_enabled_unknown_server_raises(sqlite_store):
    with pytest.raises(ValueError, match="No such MCP server"):
        store.set_enabled(sqlite_store, "does-not-exist", True)


def test_set_safety_level_roundtrip(sqlite_store):
    store.add_server(sqlite_store, name="srv1", transport="http", url="http://x")

    row = store.set_safety_level(sqlite_store, "srv1", "LOW")
    assert row.default_safety_level == "LOW"
    assert store.list_servers(sqlite_store)[0].default_safety_level == "LOW"


def test_set_safety_level_invalid_raises(sqlite_store):
    store.add_server(sqlite_store, name="srv1", transport="http", url="http://x")
    with pytest.raises(ValueError, match="default_safety_level"):
        store.set_safety_level(sqlite_store, "srv1", "NOPE")


def test_remove_server(sqlite_store):
    store.add_server(sqlite_store, name="srv1", transport="http", url="http://x")
    store.add_server(sqlite_store, name="srv2", transport="http", url="http://y")

    store.remove_server(sqlite_store, "srv1")

    assert [r.name for r in store.list_servers(sqlite_store)] == ["srv2"]


def test_remove_unknown_server_raises(sqlite_store):
    with pytest.raises(ValueError, match="No such MCP server"):
        store.remove_server(sqlite_store, "does-not-exist")
