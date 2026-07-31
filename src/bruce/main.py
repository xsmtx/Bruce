"""FastAPI app factory and entrypoint: `uvicorn bruce.main:app`."""

from __future__ import annotations

from contextlib import asynccontextmanager

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from bruce.agents.factory import build_agent_coordinator
from bruce.ai.conversation import ConversationManager
from bruce.ai.personality import seed_traits
from bruce.ai.providers.registry import build_provider
from bruce.api.routes import (
    actions,
    agents,
    chat,
    health,
    mcp,
    memory,
    plugins,
    skills,
    system,
    voice,
)
from bruce.api.security import require_token
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.config import PROJECT_ROOT, Settings, get_settings
from bruce.core.di import Container
from bruce.core.events import get_event_bus
from bruce.core.logging import configure_logging, get_logger
from bruce.mcp.client_manager import get_mcp_client_manager
from bruce.memory.memory_manager import MemoryManager
from bruce.memory.store import SqliteStore
from bruce.memory.vector_store import VectorStore
from bruce.plugins.manager import PluginManager
from bruce.search.factory import build_file_index_loop
from bruce.skills.history import ToolCallHistory
from bruce.skills.store import SkillStore
from bruce.vision.factory import build_vision_loop
from bruce.voice.factory import build_voice_loop

logger = get_logger(__name__)

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def build_container(settings: Settings) -> Container:
    event_bus = get_event_bus()

    sqlite = SqliteStore(settings.sqlite_url)
    vector_store = VectorStore(
        chroma_path=settings.chroma_path,
        collection_name=settings.memory.chroma_collection,
        embedding_base_url=settings.llm.base_url,
        embedding_model=settings.memory.embedding_model,
    )

    provider = build_provider(settings.llm)
    classifier_model = settings.memory.classifier_model
    if classifier_model and classifier_model != settings.llm.model:
        classifier_config = settings.llm.model_copy(update={"model": classifier_model})
        classifier_provider = build_provider(classifier_config)
    else:
        classifier_provider = provider

    memory_manager = MemoryManager(
        sqlite=sqlite,
        vector_store=vector_store,
        classifier_provider=classifier_provider,
        max_history_turns=settings.llm.max_history_turns,
        max_retrieved_facts=settings.memory.max_retrieved_facts,
    )

    plugin_manager = PluginManager(enabled=settings.plugins.enabled)
    pending_actions = PendingActionManager(
        sqlite=sqlite, plugin_manager=plugin_manager, event_bus=event_bus
    )
    tool_call_history = ToolCallHistory(sqlite=sqlite)
    skill_store = SkillStore(sqlite=sqlite, plugin_manager=plugin_manager)

    seed_traits(sqlite, settings.personality)

    agent_coordinator = build_agent_coordinator(
        settings, provider, plugin_manager, pending_actions, event_bus, tool_call_history
    )

    conversation_manager = ConversationManager(
        provider=provider,
        memory=memory_manager,
        sqlite=sqlite,
        personality_config=settings.personality,
        plugins=plugin_manager,
        pending_actions=pending_actions,
        event_bus=event_bus,
        tool_call_history=tool_call_history,
        temperature=settings.llm.temperature,
        coordinator=agent_coordinator,
    )

    return Container(
        settings=settings,
        event_bus=event_bus,
        sqlite=sqlite,
        memory_manager=memory_manager,
        plugin_manager=plugin_manager,
        pending_actions=pending_actions,
        tool_call_history=tool_call_history,
        skill_store=skill_store,
        conversation_manager=conversation_manager,
        mcp_client_manager=get_mcp_client_manager(),
        agent_coordinator=agent_coordinator,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging()

    if settings.server.host not in _LOOPBACK_HOSTS and settings.server.api_token is None:
        raise RuntimeError(
            "Refusing to start: settings.server.host is non-loopback "
            f"({settings.server.host!r}) but no server.api_token is set. "
            "Set BRUCE_SERVER__API_TOKEN before binding to a network interface."
        )

    container = build_container(settings)
    await container.plugin_manager.load_enabled()
    app.state.container = container

    if settings.voice.enabled:
        try:
            container.voice_loop = build_voice_loop(
                settings,
                container.conversation_manager,
                container.pending_actions,
                container.event_bus,
            )
            container.voice_loop.start()
        except Exception:
            logger.exception(
                "voice_loop_startup_failed",
                hint="run scripts/download_voice_models.py, then check voice.* config",
            )

    if settings.vision.enabled:
        try:
            container.vision_loop = build_vision_loop(settings, container.event_bus)
            container.vision_loop.start()
        except Exception:
            logger.exception(
                "vision_loop_startup_failed",
                hint="run `ollama pull moondream:1.8b` first, then check vision.* config",
            )

    if settings.search.enabled:
        try:
            container.file_index_loop = build_file_index_loop(settings)
            container.file_index_loop.start()
        except Exception:
            logger.exception(
                "file_index_loop_startup_failed",
                hint="check search.watched_paths and search.* config",
            )

    logger.info(
        "bruce_started",
        llm_provider=settings.llm.provider,
        llm_model=settings.llm.model,
        plugins=[p["key"] for p in container.plugin_manager.list_plugins()],
        voice_enabled=settings.voice.enabled,
        vision_enabled=settings.vision.enabled,
        search_enabled=settings.search.enabled,
        agents_enabled=settings.agents.enabled,
    )
    yield
    if container.voice_loop is not None:
        await container.voice_loop.stop()
    if container.vision_loop is not None:
        await container.vision_loop.stop()
    if container.file_index_loop is not None:
        await container.file_index_loop.stop()
    await container.plugin_manager.unload_all()
    logger.info("bruce_stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Bruce", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.server.cors_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    auth = [Depends(require_token)]
    app.include_router(health.router, prefix="/api", dependencies=auth)
    app.include_router(chat.router, prefix="/api", dependencies=auth)
    app.include_router(memory.router, prefix="/api", dependencies=auth)
    app.include_router(plugins.router, prefix="/api", dependencies=auth)
    app.include_router(voice.router, prefix="/api", dependencies=auth)
    app.include_router(actions.router, prefix="/api", dependencies=auth)
    app.include_router(mcp.router, prefix="/api", dependencies=auth)
    app.include_router(agents.router, prefix="/api", dependencies=auth)
    app.include_router(system.router, prefix="/api", dependencies=auth)
    app.include_router(skills.router, prefix="/api", dependencies=auth)

    # Websocket routers: no router-level auth dependency (see each module's
    # ws_router comment) -- each websocket handler checks the token itself.
    app.include_router(chat.ws_router, prefix="/api")
    app.include_router(voice.ws_router, prefix="/api")
    app.include_router(actions.ws_router, prefix="/api")
    app.include_router(agents.ws_router, prefix="/api")

    static_dir = PROJECT_ROOT / "src" / "bruce" / "web" / "static"
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="web")

    return app


app = create_app()


def run() -> None:
    """Entrypoint (`bruce-serve`) that actually reads settings.server.host/port,
    unlike the raw `uvicorn bruce.main:app` CLI invocation documented for local
    dev, which only ever binds loopback. Use this for remote/LAN access."""
    settings = get_settings()
    uvicorn.run("bruce.main:app", host=settings.server.host, port=settings.server.port)


if __name__ == "__main__":
    run()
