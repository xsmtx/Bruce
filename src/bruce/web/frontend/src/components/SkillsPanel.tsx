import { useEffect, useState } from 'react'
import { useSkills } from '../hooks/useSkills'
import type { DetectedPattern, Skill, SkillRunResult } from '../types'

function SkillDeleteButton({ onDelete }: { onDelete: () => void }) {
  const [confirming, setConfirming] = useState(false)

  useEffect(() => {
    if (!confirming) return
    const timer = setTimeout(() => setConfirming(false), 3000)
    return () => clearTimeout(timer)
  }, [confirming])

  if (confirming) {
    return (
      <button
        type="button"
        className="fact-delete confirm"
        onClick={() => {
          setConfirming(false)
          onDelete()
        }}
      >
        Confirm?
      </button>
    )
  }
  return (
    <button type="button" className="fact-delete" onClick={() => setConfirming(true)}>
      Delete
    </button>
  )
}

interface RunSkillFormProps {
  skill: Skill
  onRun: (sessionId: string, args: Record<string, unknown>[]) => Promise<SkillRunResult>
}

function RunSkillForm({ skill, onRun }: RunSkillFormProps) {
  const [sessionId, setSessionId] = useState(() => localStorage.getItem('bruce_session_id') ?? '')
  const [argsText, setArgsText] = useState(() =>
    JSON.stringify(
      skill.tool_sequence.map(() => ({})),
      null,
      2
    )
  )
  const [result, setResult] = useState<SkillRunResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [running, setRunning] = useState(false)

  async function handleRun() {
    setError(null)
    setResult(null)
    let parsed: unknown
    try {
      parsed = JSON.parse(argsText)
    } catch {
      setError('Arguments must be valid JSON.')
      return
    }
    if (!Array.isArray(parsed)) {
      setError('Arguments must be a JSON array, one object per step.')
      return
    }
    setRunning(true)
    try {
      setResult(await onRun(sessionId, parsed as Record<string, unknown>[]))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setRunning(false)
    }
  }

  return (
    <div className="skill-run-form">
      <label className="skill-run-label">
        Session ID
        <input type="text" value={sessionId} onChange={(e) => setSessionId(e.target.value)} />
      </label>
      <label className="skill-run-label">
        Arguments (JSON array, one object per step)
        <textarea value={argsText} onChange={(e) => setArgsText(e.target.value)} rows={4} />
      </label>
      <button type="button" className="skill-run-submit" onClick={handleRun} disabled={running}>
        Run now
      </button>
      {error && <div className="panel-error">Error: {error}</div>}
      {result && (
        <div className="skill-run-result">
          {result.steps.map((step, i) => (
            <div key={i} className={`skill-step ${step.status}`}>
              <div className="skill-step-tool">
                {step.tool_name} — {step.status}
              </div>
              {step.status === 'executed' && <div className="skill-step-detail">{step.result}</div>}
              {step.status === 'deferred' && (
                <div className="skill-step-detail">
                  Needs approval — pending action {step.pending_action_id}. Approve it from a pending-action
                  card in the chat, or via /api/actions/{step.pending_action_id}/approve.
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

interface SkillsPanelProps {
  active: boolean
}

export function SkillsPanel({ active }: SkillsPanelProps) {
  const { skills, patterns, loading, error, refresh, deleteSkill, saveAsSkill, runSkill } = useSkills()
  const [openRunId, setOpenRunId] = useState<string | null>(null)

  useEffect(() => {
    if (active) refresh()
  }, [active, refresh])

  const suggested = patterns.filter((p: DetectedPattern) => !p.already_saved)

  return (
    <>
      <div className="panel-section">
        <div className="panel-section-header">
          <span>Suggested ({suggested.length})</span>
          <button type="button" className="panel-refresh" onClick={refresh} disabled={loading}>
            Refresh
          </button>
        </div>
        {error && <div className="panel-error">Error: {error}</div>}
        {!error && !loading && suggested.length === 0 && (
          <div className="panel-empty">No repeated patterns detected yet.</div>
        )}
        <ul className="pattern-list">
          {suggested.map((pattern) => (
            <li key={pattern.tool_sequence.join('|')} className="pattern-item">
              <div className="pattern-tools">{pattern.tool_sequence.join(' → ')}</div>
              <div className="pattern-meta">
                {pattern.occurrences}× across {pattern.session_ids.length} session
                {pattern.session_ids.length === 1 ? '' : 's'}
              </div>
              <button type="button" className="panel-refresh" onClick={() => saveAsSkill(pattern)}>
                Save as Skill
              </button>
            </li>
          ))}
        </ul>
      </div>

      <div className="panel-section">
        <div className="panel-section-header">
          <span>Skills ({skills.length})</span>
        </div>
        {!loading && skills.length === 0 && <div className="panel-empty">No skills saved yet.</div>}
        <ul className="skill-list">
          {skills.map((skill) => (
            <li key={skill.id} className="skill-item">
              <div className="skill-name">{skill.name}</div>
              <div className="skill-tools">{skill.tool_sequence.join(' → ')}</div>
              <span className={`skill-safety-badge${skill.requires_confirmation ? ' confirm' : ''}`}>
                {skill.safety_level}
              </span>
              <div className="skill-item-buttons">
                <button
                  type="button"
                  className="panel-refresh"
                  onClick={() => setOpenRunId(openRunId === skill.id ? null : skill.id)}
                >
                  {openRunId === skill.id ? 'Close' : 'Run'}
                </button>
                <SkillDeleteButton onDelete={() => deleteSkill(skill.id)} />
              </div>
              {openRunId === skill.id && (
                <RunSkillForm skill={skill} onRun={(sid, args) => runSkill(skill.id, sid, args)} />
              )}
            </li>
          ))}
        </ul>
      </div>
    </>
  )
}
