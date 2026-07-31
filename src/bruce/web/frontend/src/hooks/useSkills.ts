import { useCallback, useState } from 'react'
import type { DetectedPattern, Skill, SkillRunResult } from '../types'
import { apiFetch } from './apiFetch'

export function useSkills() {
  const [skills, setSkills] = useState<Skill[]>([])
  const [patterns, setPatterns] = useState<DetectedPattern[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [skillsRes, patternsRes] = await Promise.all([
        apiFetch('/api/skills'),
        apiFetch('/api/skills/patterns'),
      ])
      if (!skillsRes.ok) throw new Error(`Request failed: ${skillsRes.status}`)
      if (!patternsRes.ok) throw new Error(`Request failed: ${patternsRes.status}`)
      setSkills(await skillsRes.json())
      setPatterns(await patternsRes.json())
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [])

  const deleteSkill = useCallback(
    async (id: string) => {
      const res = await apiFetch(`/api/skills/${id}`, { method: 'DELETE' })
      if (!res.ok) throw new Error(`Request failed: ${res.status}`)
      await refresh()
    },
    [refresh]
  )

  const saveAsSkill = useCallback(
    async (pattern: DetectedPattern) => {
      const res = await apiFetch('/api/skills', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: pattern.tool_sequence.join(' → '), tool_sequence: pattern.tool_sequence }),
      })
      if (!res.ok) throw new Error(`Request failed: ${res.status}`)
      await refresh()
    },
    [refresh]
  )

  const runSkill = useCallback(
    async (id: string, sessionId: string, args: Record<string, unknown>[]): Promise<SkillRunResult> => {
      const res = await apiFetch(`/api/skills/${id}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId, arguments: args }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || `Request failed: ${res.status}`)
      return data as SkillRunResult
    },
    []
  )

  return { skills, patterns, loading, error, refresh, deleteSkill, saveAsSkill, runSkill }
}
