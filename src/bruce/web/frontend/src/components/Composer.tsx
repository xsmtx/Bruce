import { useRef, type KeyboardEvent, type FormEvent } from 'react'

interface ComposerProps {
  onSend: (text: string) => void
  disabled: boolean
}

export function Composer({ onSend, disabled }: ComposerProps) {
  const inputRef = useRef<HTMLTextAreaElement>(null)

  function autoGrow() {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 160) + 'px'
  }

  function submit() {
    const el = inputRef.current
    if (!el) return
    const text = el.value.trim()
    if (!text) return
    el.value = ''
    autoGrow()
    onSend(text)
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    submit()
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  return (
    <form className="composer" id="composer" onSubmit={handleSubmit}>
      <textarea
        id="input"
        ref={inputRef}
        placeholder="Message Bruce..."
        rows={1}
        onInput={autoGrow}
        onKeyDown={handleKeyDown}
      />
      <button id="send-btn" type="submit" disabled={disabled} aria-label="Send">
        ↑
      </button>
    </form>
  )
}
