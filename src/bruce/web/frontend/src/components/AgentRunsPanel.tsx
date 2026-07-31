import { useAgentRuns } from '../hooks/useAgentRuns'
import type { AgentRun } from '../types'

interface AgentRunsPanelProps {
  active: boolean
}

const PHASE_LABELS: Record<AgentRun['phase'], string> = {
  architect: 'Architect reviewing approach',
  planning: 'Planning',
  executing: 'Executing',
  reviewing: 'Reviewing',
  security: 'Security review',
}

function phaseLabel(run: AgentRun): string {
  const base = PHASE_LABELS[run.phase]
  if (run.phase === 'executing' && run.executor) return `${base} (${run.executor})`
  if (run.phase === 'reviewing' && run.round !== null) return `${base} (round ${run.round + 1})`
  return base
}

function elapsedLabel(startedAt: string): string {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(startedAt).getTime()) / 1000))
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`
}

export function AgentRunsPanel({ active }: AgentRunsPanelProps) {
  const status = useAgentRuns(active)

  return (
    <div className="panel-section">
      <div className="panel-section-header">
        <span>Agents ({status.runs.length})</span>
      </div>
      {!status.enabled && <div className="panel-empty">Multi-agent Coordinator disabled.</div>}
      {status.enabled && status.runs.length === 0 && <div className="panel-empty">No active agent runs.</div>}
      {status.enabled && status.runs.length > 0 && (
        <ul className="agent-run-list">
          {status.runs.map((run) => (
            <li key={run.session_id} className="agent-run-item">
              <div className="agent-run-session">{run.session_id.slice(0, 12)}</div>
              <div className="agent-run-phase">{phaseLabel(run)}</div>
              <div className="agent-run-elapsed">{elapsedLabel(run.started_at)}</div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
