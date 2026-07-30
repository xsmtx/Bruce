"""Risk classification for tool calls.

Every tool a plugin exposes declares a `SafetyLevel`. `ConversationManager`
uses `requires_confirmation` to decide whether a proposed tool call executes
immediately or becomes a `PendingAction` awaiting explicit human approval —
never the model's own judgment (see docs/ARCHITECTURE.md's "Confirmation
framework" section for why that distinction matters).
"""

from __future__ import annotations

from enum import IntEnum


class SafetyLevel(IntEnum):
    READ_ONLY = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @property
    def requires_confirmation(self) -> bool:
        return self >= SafetyLevel.MEDIUM
