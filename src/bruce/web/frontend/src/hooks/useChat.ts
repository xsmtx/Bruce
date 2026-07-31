import { useCallback, useEffect, useRef, useState } from 'react'
import { apiFetch } from './apiFetch'

const SESSION_KEY = 'bruce_session_id'

function getSessionId(): string {
  let sessionId = localStorage.getItem(SESSION_KEY)
  if (!sessionId) {
    sessionId = crypto.randomUUID()
    localStorage.setItem(SESSION_KEY, sessionId)
  }
  return sessionId
}

export interface UseChatOptions {
  onUserMessage: (text: string) => string
  onAssistantStart: () => string
  onAssistantChunk: (id: string, text: string) => void
  onAssistantError: (id: string, message: string) => void
  onAssistantDone: (id: string) => void
}

export function useChat({
  onUserMessage,
  onAssistantStart,
  onAssistantChunk,
  onAssistantError,
  onAssistantDone,
}: UseChatOptions) {
  const [sending, setSending] = useState(false)
  const sessionIdRef = useRef(getSessionId())
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  const sendMessage = useCallback(
    async (text: string) => {
      onUserMessage(text)
      const assistantId = onAssistantStart()
      setSending(true)

      const controller = new AbortController()
      abortRef.current = controller

      try {
        const res = await apiFetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: sessionIdRef.current, message: text }),
          signal: controller.signal,
        })
        if (!res.ok || !res.body) {
          throw new Error(`Request failed: ${res.status}`)
        }

        const reader = res.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        let fullText = ''

        while (true) {
          const { value, done } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })

          const events = buffer.split('\n\n')
          buffer = events.pop() ?? ''

          for (const raw of events) {
            const lines = raw.split('\n')
            const eventLine = lines.find((l) => l.startsWith('event: '))
            const dataLine = lines.find((l) => l.startsWith('data: '))
            if (!eventLine || !dataLine) continue
            const eventName = eventLine.slice('event: '.length)
            const data = JSON.parse(dataLine.slice('data: '.length))

            if (eventName === 'chunk') {
              fullText += data.text
              onAssistantChunk(assistantId, fullText)
            } else if (eventName === 'error') {
              onAssistantError(assistantId, data.message)
            }
          }
        }
      } catch (err) {
        if (controller.signal.aborted) return
        const message = err instanceof Error ? err.message : String(err)
        onAssistantError(assistantId, message)
      } finally {
        onAssistantDone(assistantId)
        setSending(false)
        abortRef.current = null
      }
    },
    [onUserMessage, onAssistantStart, onAssistantChunk, onAssistantError, onAssistantDone]
  )

  return { sendMessage, sending }
}
