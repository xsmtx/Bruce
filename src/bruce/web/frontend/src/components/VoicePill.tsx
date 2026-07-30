import type { VoiceState } from '../hooks/useVoiceEvents'

interface VoicePillProps {
  state: VoiceState
  label: string
  disabled: boolean
  onClick: () => void
}

export function VoicePill({ state, label, disabled, onClick }: VoicePillProps) {
  const stateClass = state === 'off' ? '' : ` ${state}`
  return (
    <button className={`voice-pill${stateClass}`} onClick={onClick} type="button" disabled={disabled}>
      <span className="voice-pill-dot" />
      <span id="voice-pill-label">{label}</span>
    </button>
  )
}
