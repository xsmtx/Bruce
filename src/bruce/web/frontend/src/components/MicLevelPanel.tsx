interface MicLevelPanelProps {
  enabled: boolean
  level: number
}

export function MicLevelPanel({ enabled, level }: MicLevelPanelProps) {
  return (
    <div className="panel-section">
      <div className="panel-section-header">
        <span>Microphone</span>
      </div>
      {!enabled && <div className="panel-empty">Voice is off.</div>}
      {enabled && (
        <div className="meter">
          <div className="meter-label">
            <span>Level</span>
            <span>{Math.round(level * 100)}%</span>
          </div>
          <div className="meter-track">
            <div className="meter-fill" style={{ width: `${Math.min(100, Math.max(0, level * 100))}%` }} />
          </div>
        </div>
      )}
    </div>
  )
}
