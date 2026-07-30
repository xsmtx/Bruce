import { useEffect, useRef } from 'react'
import type { PendingAction } from '../types'
import type { TimelineAction } from '../timelineReducer'

function wsUrl(path: string): string {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${location.host}${path}`
}

export function useActionEvents(dispatch: React.Dispatch<TimelineAction>) {
  const dispatchRef = useRef(dispatch)
  dispatchRef.current = dispatch

  useEffect(() => {
    const ws = new WebSocket(wsUrl('/api/ws/action-events'))
    ws.onmessage = (evt) => {
      const msg = JSON.parse(evt.data)
      if (msg.topic === 'conversation.pending_actions') {
        for (const action of msg.payload.actions as PendingAction[]) {
          dispatchRef.current({ type: 'upsert_pending_action', action })
        }
      } else if (msg.topic === 'automation.action_resolved') {
        dispatchRef.current({ type: 'upsert_pending_action', action: msg.payload as PendingAction })
      }
    }
    return () => ws.close()
  }, [])

  async function resolveAction(actionId: string, decision: 'approve' | 'deny') {
    const res = await fetch(`/api/actions/${actionId}/${decision}`, { method: 'POST' })
    const data = await res.json()
    if (!res.ok) throw new Error(data.detail || `Request failed: ${res.status}`)
    dispatchRef.current({ type: 'upsert_pending_action', action: data as PendingAction })
  }

  return { resolveAction }
}
