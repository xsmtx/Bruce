import { useCallback, useState } from 'react'
import type { Fact } from '../types'
import { apiFetch } from './apiFetch'

export function useMemoryFacts() {
  const [facts, setFacts] = useState<Fact[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await apiFetch('/api/memory/facts')
      if (!res.ok) throw new Error(`Request failed: ${res.status}`)
      setFacts(await res.json())
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [])

  const deleteFact = useCallback(async (id: string) => {
    const res = await apiFetch(`/api/memory/facts/${id}`, { method: 'DELETE' })
    if (!res.ok) throw new Error(`Request failed: ${res.status}`)
    setFacts((prev) => prev.filter((f) => f.id !== id))
  }, [])

  return { facts, loading, error, refresh, deleteFact }
}
