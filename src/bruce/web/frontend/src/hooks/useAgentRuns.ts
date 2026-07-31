import { useEffect, useState } from 'react'
import type { AgentsStatus } from '../types'
import { apiFetch } from './apiFetch'

const POLL_INTERVAL_MS = 3000

const EMPTY_STATUS: AgentsStatus = { enabled: false, runs: [] }

export function useAgentRuns(active: boolean) {
  const [status, setStatus] = useState<AgentsStatus>(EMPTY_STATUS)

  useEffect(() => {
    if (!active) return

    let cancelled = false

    async function poll() {
      try {
        const res = await apiFetch('/api/agents/active')
        if (!res.ok) return
        const data = await res.json()
        if (!cancelled) setStatus(data)
      } catch {
        // Transient fetch failure -- next poll tick will retry.
      }
    }

    poll()
    const timer = setInterval(poll, POLL_INTERVAL_MS)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [active])

  return status
}
