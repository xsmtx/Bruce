import { useCallback, useState } from 'react'
import type { Plugin } from '../types'
import { apiFetch } from './apiFetch'

export function usePlugins() {
  const [plugins, setPlugins] = useState<Plugin[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await apiFetch('/api/plugins')
      if (!res.ok) throw new Error(`Request failed: ${res.status}`)
      setPlugins(await res.json())
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }, [])

  return { plugins, loading, error, refresh }
}
