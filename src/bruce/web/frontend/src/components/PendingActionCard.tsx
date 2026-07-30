import { useState } from 'react'
import type { PendingAction } from '../types'

interface PendingActionCardProps {
  action: PendingAction
  onResolve: (actionId: string, decision: 'approve' | 'deny') => Promise<void>
}

export function PendingActionCard({ action, onResolve }: PendingActionCardProps) {
  const [error, setError] = useState<string | null>(null)
  const resolving = action.status !== 'pending'

  async function handleClick(decision: 'approve' | 'deny') {
    setError(null)
    try {
      await onResolve(action.id, decision)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  let statusText = ''
  let resolvedClass = ''
  if (action.status === 'executed') {
    statusText = `Done: ${action.result ?? ''}`
    resolvedClass = 'resolved-approved'
  } else if (action.status === 'denied') {
    statusText = 'Denied.'
    resolvedClass = 'resolved-denied'
  } else if (action.status === 'failed') {
    statusText = `Failed: ${action.result ?? ''}`
    resolvedClass = 'resolved-denied'
  } else if (error) {
    statusText = `Error: ${error}`
  }

  return (
    <div className={`bubble pending-action${resolvedClass ? ` ${resolvedClass}` : ''}`}>
      <div className="pending-action-header">Confirmation needed</div>
      <div className="pending-action-tool">{action.tool_name}</div>
      <div className="pending-action-args">{JSON.stringify(action.arguments)}</div>
      <div className="pending-action-buttons">
        <button
          type="button"
          className="approve-btn"
          disabled={resolving}
          onClick={() => handleClick('approve')}
        >
          Approve
        </button>
        <button type="button" className="deny-btn" disabled={resolving} onClick={() => handleClick('deny')}>
          Deny
        </button>
      </div>
      <div className="pending-action-status">{statusText}</div>
    </div>
  )
}
