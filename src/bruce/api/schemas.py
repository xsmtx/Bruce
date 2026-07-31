from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str
    message: str


class FactOut(BaseModel):
    id: str
    category: str
    content: str
    created_at: str


class PluginOut(BaseModel):
    key: str
    name: str
    description: str


class HealthOut(BaseModel):
    status: str
    llm_provider: str
    llm_model: str


class VoiceStatusOut(BaseModel):
    enabled: bool
    running: bool
    state: str


class SystemStatusOut(BaseModel):
    available: bool
    cpu_percent: float | None = None
    mem_percent: float | None = None
    mem_used_gb: float | None = None
    mem_total_gb: float | None = None
    gpu_name: str | None = None
    gpu_util_percent: float | None = None
    gpu_mem_used_mb: float | None = None
    gpu_mem_total_mb: float | None = None
    gpu_temp_c: float | None = None


class MCPServerIn(BaseModel):
    name: str
    transport: str  # "stdio" | "http"
    command: str | None = None
    args: list[str] = []
    env: dict[str, str] | None = None
    url: str | None = None
    default_safety_level: str = "HIGH"
    enabled: bool = True


class MCPServerPatch(BaseModel):
    default_safety_level: str


class MCPServerOut(BaseModel):
    name: str
    transport: str
    command: str | None
    args: list[str]
    env: dict[str, str] | None
    url: str | None
    default_safety_level: str
    enabled: bool
    connected: bool
    source: str
    created_at: str


class AgentRunOut(BaseModel):
    session_id: str
    phase: str
    executor: str | None
    round: int | None
    started_at: str
    updated_at: str


class AgentsStatusOut(BaseModel):
    enabled: bool
    runs: list[AgentRunOut]


class ToolCallLogOut(BaseModel):
    id: str
    session_id: str
    tool_name: str
    arguments: dict[str, Any]
    safety_level: str
    required_confirmation: bool
    created_at: str


class DetectedPatternOut(BaseModel):
    tool_sequence: list[str]
    occurrences: int
    session_ids: list[str]
    already_saved: bool


class SkillCreateIn(BaseModel):
    name: str
    tool_sequence: list[str] = Field(min_length=1)
    rollback_notes: str | None = None
    source: str = "manual"


class SkillOut(BaseModel):
    id: str
    name: str
    tool_sequence: list[str]
    safety_level: str
    requires_confirmation: bool
    rollback_notes: str | None
    source: str
    created_at: str


class SkillRunIn(BaseModel):
    session_id: str
    arguments: list[dict[str, Any]]


class SkillStepOut(BaseModel):
    tool_name: str
    status: str  # "executed" | "deferred"
    result: str | None
    pending_action_id: str | None


class SkillRunOut(BaseModel):
    skill_id: str
    session_id: str
    completed: bool
    steps: list[SkillStepOut]


class PendingActionOut(BaseModel):
    id: str
    session_id: str
    tool_name: str
    arguments: dict[str, Any]
    safety_level: str
    status: str
    result: str | None
    created_at: str
    resolved_at: str | None
