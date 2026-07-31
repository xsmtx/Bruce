// Mirrors the payload shapes the backend actually sends — see
// api/schemas.py's PendingActionOut and the agent.* event payloads
// published in agents/coordinator.py.

export interface PendingAction {
  id: string
  session_id: string
  tool_name: string
  arguments: Record<string, unknown>
  safety_level: string
  status: 'pending' | 'approving' | 'executed' | 'denied' | 'failed'
  result: string | null
  created_at: string
  resolved_at: string | null
}

export interface ArchitectureDecidedPayload {
  session_id: string
  approach: string
  security_review: boolean
}

export interface AgentPlanPayload {
  session_id: string
  plan: string
  executor: string
}

export interface ReviewVerdictPayload {
  session_id: string
  round: number
  passed: boolean
  comments: string
}

export interface SecurityVerdictPayload {
  session_id: string
  passed: boolean
  comments: string
}

// Mirrors api/schemas.py's FactOut / PluginOut.
export interface Fact {
  id: string
  category: string
  content: string
  created_at: string
}

export interface Plugin {
  key: string
  name: string
  description: string
}

// Mirrors api/schemas.py's SystemStatusOut.
export interface SystemStatus {
  available: boolean
  cpu_percent: number | null
  mem_percent: number | null
  mem_used_gb: number | null
  mem_total_gb: number | null
  gpu_name: string | null
  gpu_util_percent: number | null
  gpu_mem_used_mb: number | null
  gpu_mem_total_mb: number | null
  gpu_temp_c: number | null
}

// Mirrors api/schemas.py's AgentRunOut / AgentsStatusOut.
export interface AgentRun {
  session_id: string
  phase: 'architect' | 'planning' | 'executing' | 'reviewing' | 'security'
  executor: string | null
  round: number | null
  started_at: string
  updated_at: string
}

export interface AgentsStatus {
  enabled: boolean
  runs: AgentRun[]
}

// Mirrors api/schemas.py's SkillOut / DetectedPatternOut.
export interface Skill {
  id: string
  name: string
  tool_sequence: string[]
  safety_level: string
  requires_confirmation: boolean
  rollback_notes: string | null
  source: string
  created_at: string
}

export interface DetectedPattern {
  tool_sequence: string[]
  occurrences: number
  session_ids: string[]
  already_saved: boolean
}

export interface SkillStepResult {
  tool_name: string
  status: 'executed' | 'deferred'
  result: string | null
  pending_action_id: string | null
}

export interface SkillRunResult {
  skill_id: string
  session_id: string
  completed: boolean
  steps: SkillStepResult[]
}

// A single ordered timeline: chat bubbles, pending-action cards, and
// agent-event cards all interleave chronologically in one scrolling
// transcript, same as the original app.js appended everything into one
// #chat element in receipt order.
export type TimelineItem =
  | { kind: 'message'; id: string; role: 'user' | 'assistant'; text: string; pending: boolean; error: boolean }
  | { kind: 'pending-action'; id: string; action: PendingAction }
  | { kind: 'architecture'; id: string; payload: ArchitectureDecidedPayload }
  | { kind: 'plan'; id: string; payload: AgentPlanPayload }
  | { kind: 'review'; id: string; payload: ReviewVerdictPayload }
  | { kind: 'security'; id: string; payload: SecurityVerdictPayload }
