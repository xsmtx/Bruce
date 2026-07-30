import { useEffect, useReducer, useState } from 'react'
import { ChatTranscript } from './components/ChatTranscript'
import { Composer } from './components/Composer'
import { VoicePill } from './components/VoicePill'
import { Scene } from './components/Scene'
import { useChat } from './hooks/useChat'
import { useVoiceEvents } from './hooks/useVoiceEvents'
import { useActionEvents } from './hooks/useActionEvents'
import { useAgentEvents } from './hooks/useAgentEvents'
import { timelineReducer } from './timelineReducer'

let seq = 0
function nextId(prefix: string): string {
  seq += 1
  return `${prefix}-${Date.now()}-${seq}`
}

export default function App() {
  const [timeline, dispatch] = useReducer(timelineReducer, [])
  const [modelTag, setModelTag] = useState('connecting…')
  const [online, setOnline] = useState(false)

  const { status: voiceStatus, toggle: toggleVoice, toggling } = useVoiceEvents()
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

  useEffect(() => {
    async function loadHealth() {
      try {
        const res = await fetch('/api/health')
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
      <header className="topbar">
        <div className="brand">
          <span className={`dot${online ? ' online' : ''}${sending ? ' busy' : ''}`} id="status-dot" />
          <span className="brand-name">Bruce</span>
        </div>
        <div className="topbar-right">
          <VoicePill state={voiceStatus.state} label={voiceStatus.label} disabled={toggling} onClick={toggleVoice} />
          <div className="model-tag" id="model-tag">
            {modelTag}
          </div>
        </div>
      </header>

      <div className="stage">
        <Scene />
      </div>

      <ChatTranscript items={timeline} onResolveAction={resolveAction} />
      <Composer onSend={sendMessage} disabled={sending} />
    </div>
  )
}
