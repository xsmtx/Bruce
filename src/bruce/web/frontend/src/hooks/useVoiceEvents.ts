import { useCallback, useEffect, useRef, useState } from 'react'
import { apiFetch } from './apiFetch'
import { wsUrl } from './wsUrl'

export type VoiceState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error' | 'off'

// The avatar always shows some idle presence -- it has no "off" look.
export type AvatarState = Exclude<VoiceState, 'off'>

export interface VoiceStatus {
  state: VoiceState
  label: string
  enabled: boolean
}

export function useVoiceEvents() {
  const [status, setStatus] = useState<VoiceStatus>({ state: 'off', label: 'voice off', enabled: false })
  const [toggling, setToggling] = useState(false)
  const [micLevel, setMicLevel] = useState(0)
  const [ttsLevel, setTtsLevel] = useState(0)
  const wsRef = useRef<WebSocket | null>(null)

  const connect = useCallback(() => {
    if (wsRef.current) return
    const ws = new WebSocket(wsUrl('/api/ws/voice-events'))
    wsRef.current = ws
    ws.onmessage = (evt) => {
      const msg = JSON.parse(evt.data)
      if (msg.topic === 'voice.state_changed') {
        const state = msg.payload.state as VoiceState
        setStatus({ state, label: state, enabled: true })
      } else if (msg.topic === 'voice.mic_level') {
        setMicLevel(msg.payload.level as number)
      } else if (msg.topic === 'voice.tts_level') {
        setTtsLevel(msg.payload.level as number)
      }
    }
    ws.onclose = () => {
      wsRef.current = null
      setMicLevel(0)
      setTtsLevel(0)
    }
  }, [])

  useEffect(() => {
    return () => {
      wsRef.current?.close()
      wsRef.current = null
    }
  }, [])

  const refreshStatus = useCallback(async () => {
    try {
      const res = await apiFetch('/api/voice/status')
      const data = await res.json()
      if (data.running) {
        setStatus({ state: data.state, label: data.state, enabled: true })
        connect()
      } else {
        setStatus({ state: 'off', label: 'voice off', enabled: false })
      }
    } catch {
      setStatus({ state: 'error', label: 'unavailable', enabled: false })
    }
  }, [connect])

  useEffect(() => {
    refreshStatus()
  }, [refreshStatus])

  const toggle = useCallback(async () => {
    setToggling(true)
    const endpoint = status.enabled ? '/api/voice/disable' : '/api/voice/enable'
    try {
      const res = await apiFetch(endpoint, { method: 'POST' })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        throw new Error(data.detail || `Request failed: ${res.status}`)
      }
      if (data.running) {
        setStatus({ state: data.state, label: data.state, enabled: true })
        connect()
      } else {
        setStatus({ state: 'off', label: 'voice off', enabled: false })
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err)
      setStatus((prev) => ({ state: 'error', label: message.slice(0, 40), enabled: prev.enabled }))
      setTimeout(() => {
        setStatus((prev) => (prev.state === 'error' ? { state: 'off', label: 'voice off', enabled: false } : prev))
      }, 4000)
    } finally {
      setToggling(false)
    }
  }, [status.enabled, connect])

  return { status, toggle, toggling, micLevel, ttsLevel }
}
