import { useEffect, useRef } from 'react'
import type { TimelineItem } from '../types'
import { PendingActionCard } from './PendingActionCard'
import { AgentEventCard } from './AgentEventCard'

interface ChatTranscriptProps {
  items: TimelineItem[]
  onResolveAction: (actionId: string, decision: 'approve' | 'deny') => Promise<void>
}

export function ChatTranscript({ items, onResolveAction }: ChatTranscriptProps) {
  const chatRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = chatRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [items])

  return (
    <div className="chat" id="chat" ref={chatRef}>
      {items.map((item) => {
        switch (item.kind) {
          case 'message':
            return (
              <div
                key={item.id}
                className={`bubble ${item.role}${item.pending ? ' pending' : ''}${item.error ? ' error' : ''}`}
              >
                {item.text}
              </div>
            )
          case 'pending-action':
            return <PendingActionCard key={item.id} action={item.action} onResolve={onResolveAction} />
          case 'architecture':
            return (
              <AgentEventCard
                key={item.id}
                header={`Approach${item.payload.security_review ? ' (flagged for security review)' : ''}`}
                body={item.payload.approach}
              />
            )
          case 'plan':
            return (
              <AgentEventCard
                key={item.id}
                header={`Plan — executor: ${item.payload.executor}`}
                body={item.payload.plan}
              />
            )
          case 'review':
            return (
              <AgentEventCard
                key={item.id}
                header={`Review (round ${item.payload.round + 1}): ${item.payload.passed ? 'PASS' : 'FAIL'}`}
                body={item.payload.comments}
                extraClass={item.payload.passed ? 'review-pass' : 'review-fail'}
              />
            )
          case 'security':
            return (
              <AgentEventCard
                key={item.id}
                header={`Security review: ${item.payload.passed ? 'PASS' : 'FAIL'}`}
                body={item.payload.comments}
                extraClass={item.payload.passed ? 'review-pass' : 'review-fail'}
              />
            )
          default:
            return null
        }
      })}
    </div>
  )
}
