"""A lightweight, explicit DI container.

No framework magic: `main.py` builds one `Container` at startup and stores it
on `app.state.container`. `api/deps.py` pulls pieces out of it for route
handlers. Deliberately not a "DI framework" — just a typed bag of singletons,
which is all an app this size needs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bruce.agents.coordinator import AgentCoordinator
    from bruce.ai.conversation import ConversationManager
    from bruce.automation.pending_actions import PendingActionManager
    from bruce.core.config import Settings
    from bruce.core.events import EventBus
    from bruce.mcp.client_manager import MCPClientManager
    from bruce.memory.memory_manager import MemoryManager
    from bruce.memory.store import SqliteStore
    from bruce.plugins.manager import PluginManager
    from bruce.search.indexer import FileIndexLoop
    from bruce.skills.history import ToolCallHistory
    from bruce.skills.store import SkillStore
    from bruce.vision.pipeline import VisionLoop
    from bruce.voice.pipeline import VoiceLoop


@dataclass
class Container:
    settings: Settings
    event_bus: EventBus
    sqlite: SqliteStore
    memory_manager: MemoryManager
    plugin_manager: PluginManager
    pending_actions: PendingActionManager
    tool_call_history: ToolCallHistory
    skill_store: SkillStore
    conversation_manager: ConversationManager
    mcp_client_manager: MCPClientManager
    voice_loop: VoiceLoop | None = None
    vision_loop: VisionLoop | None = None
    file_index_loop: FileIndexLoop | None = None
    agent_coordinator: AgentCoordinator | None = None
