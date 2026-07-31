"""api/routes/system.py tests. The "available" path is exercised through
a real running app (system_info is enabled by default) so the numbers
are genuinely collected, not mocked; the "unavailable" path is tested
directly against the route function with a minimal stub container, since
building a real app with system_info excluded would mean fighting
pydantic-settings' env-var list encoding for no real benefit."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from bruce.api.routes.system import get_system_status
from bruce.core.config import get_settings
from bruce.plugins.manager import PluginManager
from tests.conftest import FakeVectorStore, StubProvider


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BRUCE_MEMORY__SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BRUCE_MEMORY__CHROMA_PATH", str(tmp_path / "chroma"))
    get_settings.cache_clear()

    import bruce.main as main_module

    monkeypatch.setattr(main_module, "build_provider", lambda config: StubProvider(reply="Hello!"))
    monkeypatch.setattr(main_module, "VectorStore", FakeVectorStore)

    app = main_module.create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


def test_system_status_available_with_real_numbers(client):
    resp = client.get("/api/system/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert 0.0 <= body["cpu_percent"] <= 100.0
    assert 0.0 <= body["mem_percent"] <= 100.0
    assert body["mem_total_gb"] > 0


async def test_route_returns_unavailable_when_plugin_not_loaded():
    plugin_manager = PluginManager(enabled=["datetime"])
    await plugin_manager.load_enabled()
    container = SimpleNamespace(plugin_manager=plugin_manager)

    result = await get_system_status(container=container)

    assert result.available is False
    assert result.cpu_percent is None
    assert result.gpu_name is None
