import { useEffect, useReducer, useState } from 'react'
import { ChatTranscript } from './components/ChatTranscript'
import { Composer } from './components/Composer'
import { VoicePill } from './components/VoicePill'
import { Scene } from './components/Scene'
import { SidePanel } from './components/SidePanel'
import { TokenGate } from './components/TokenGate'
import { useChat } from './hooks/useChat'
import { useVoiceEvents, type AvatarState, type VoiceStatus } from './hooks/useVoiceEvents'
import { useActionEvents } from './hooks/useActionEvents'
import { useAgentEvents } from './hooks/useAgentEvents'
import { apiFetch, setUnauthorizedHandler } from './hooks/apiFetch'
import { timelineReducer } from './timelineReducer'

let seq = 0
function nextId(prefix: string): string {
  seq += 1
  return `${prefix}-${Date.now()}-${seq}`
}

// Voice state is authoritative whenever voice is enabled; text-only mode
// has no mic/TTS, so it can only ever show thinking (a request in
// flight) or idle.
function deriveAvatarState(voiceStatus: VoiceStatus, sending: boolean): AvatarState {
  if (voiceStatus.enabled) return voiceStatus.state === 'off' ? 'idle' : voiceStatus.state
  return sending ? 'thinking' : 'idle'
}

export default function App() {
  const [timeline, dispatch] = useReducer(timelineReducer, [])
  const [modelTag, setModelTag] = useState('connecting…')
  const [online, setOnline] = useState(false)
  const [panelOpen, setPanelOpen] = useState(false)
  const [authRequired, setAuthRequired] = useState(false)

  const { status: voiceStatus, toggle: toggleVoice, toggling, micLevel, ttsLevel } = useVoiceEvents()
  const { resolveAction } = useActionEvents(dispatch)
  useAgentEvents(dispatch)

  const { sendMessage, sending } = useChat({
    onUserMessage: (text) => {
      const id = nextId('user')
      dispatch({ type: 'add_user_message', id, text })
      return id
    },
    onAssistantStart: () => {
      const id = nextId('assistant')
      dispatch({ type: 'add_assistant_placeholder', id })
      return id
    },
    onAssistantChunk: (id, text) => dispatch({ type: 'update_assistant_chunk', id, text }),
    onAssistantError: (id, message) => dispatch({ type: 'assistant_error', id, message }),
    onAssistantDone: (id) => dispatch({ type: 'assistant_done', id }),
  })

  const avatarState = deriveAvatarState(voiceStatus, sending)

  useEffect(() => {
    setUnauthorizedHandler(() => setAuthRequired(true))
  }, [])

  useEffect(() => {
    async function loadHealth() {
      try {
        const res = await apiFetch('/api/health')
        const data = await res.json()
        setModelTag(`${data.llm_provider} · ${data.llm_model}`)
        setOnline(true)
      } catch {
        setModelTag('offline')
        setOnline(false)
      }
    }
    loadHealth()
  }, [])

  return (
    <div className="app">
      {authRequired && <TokenGate />}
      <header className="topbar">
        <div className="brand">
          <span className={`dot${online ? ' online' : ''}${sending ? ' busy' : ''}`} id="status-dot" />
          <span className="brand-name">Bruce</span>
        </div>
        <div className="topbar-right">
          <VoicePill state={voiceStatus.state} label={voiceStatus.label} disabled={toggling} onClick={toggleVoice} />
          <button
            type="button"
            className="panel-toggle"
            onClick={() => setPanelOpen((v) => !v)}
            aria-label="Toggle system panel"
          >
            ⚙
          </button>
          <div className="model-tag" id="model-tag">
            {modelTag}
          </div>
        </div>
      </header>

      <div className="stage">
        <Scene state={avatarState} ttsLevel={ttsLevel} />
      </div>

      <ChatTranscript items={timeline} onResolveAction={resolveAction} />
      <Composer onSend={sendMessage} disabled={sending} />

      <SidePanel
        open={panelOpen}
        onClose={() => setPanelOpen(false)}
        voiceEnabled={voiceStatus.enabled}
        micLevel={micLevel}
      />
    </div>
  )
}
