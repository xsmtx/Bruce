import { useEffect, useState } from 'react'
import type { SystemStatus } from '../types'
import { apiFetch } from './apiFetch'

const POLL_INTERVAL_MS = 3000

const EMPTY_STATUS: SystemStatus = {
  available: false,
  cpu_percent: null,
  mem_percent: null,
  mem_used_gb: null,
  mem_total_gb: null,
  gpu_name: null,
  gpu_util_percent: null,
  gpu_mem_used_mb: null,
  gpu_mem_total_mb: null,
  gpu_temp_c: null,
}

export function useSystemStatus(active: boolean) {
  const [status, setStatus] = useState<SystemStatus>(EMPTY_STATUS)

  useEffect(() => {
    if (!active) return

    let cancelled = false

    async function poll() {
      try {
        const res = await apiFetch('/api/system/status')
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
