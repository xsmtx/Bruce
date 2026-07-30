interface AgentEventCardProps {
  header: string
  body: string
  extraClass?: string
}

export function AgentEventCard({ header, body, extraClass }: AgentEventCardProps) {
  return (
    <div className={`bubble agent-event${extraClass ? ` ${extraClass}` : ''}`}>
      <div className="agent-event-header">{header}</div>
      <div className="agent-event-body">{body}</div>
    </div>
  )
}
