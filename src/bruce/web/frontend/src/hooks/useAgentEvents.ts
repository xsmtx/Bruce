import { useEffect, useRef } from 'react'
import type { TimelineAction } from '../timelineReducer'

function wsUrl(path: string): string {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${location.host}${path}`
}

let seq = 0
function nextId(prefix: string): string {
  seq += 1
  return `${prefix}-${Date.now()}-${seq}`
}

export function useAgentEvents(dispatch: React.Dispatch<TimelineAction>) {
  const dispatchRef = useRef(dispatch)
  dispatchRef.current = dispatch

  useEffect(() => {
    const ws = new WebSocket(wsUrl('/api/ws/agent-events'))
    ws.onmessage = (evt) => {
      const msg = JSON.parse(evt.data)
      if (msg.topic === 'agent.architecture_decided') {
        dispatchRef.current({ type: 'add_architecture', id: nextId('arch'), payload: msg.payload })
      } else if (msg.topic === 'agent.plan_created') {
        dispatchRef.current({ type: 'add_plan', id: nextId('plan'), payload: msg.payload })
      } else if (msg.topic === 'agent.review_verdict') {
        dispatchRef.current({ type: 'add_review', id: nextId('review'), payload: msg.payload })
      } else if (msg.topic === 'agent.security_verdict') {
        dispatchRef.current({ type: 'add_security', id: nextId('security'), payload: msg.payload })
      }
    }
    return () => ws.close()
  }, [])
}
