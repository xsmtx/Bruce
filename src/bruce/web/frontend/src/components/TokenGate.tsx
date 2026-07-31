import { useState } from 'react'
import { TOKEN_KEY } from '../hooks/apiFetch'

export function TokenGate() {
  const [value, setValue] = useState('')

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    const trimmed = value.trim()
    if (!trimmed) return
    localStorage.setItem(TOKEN_KEY, trimmed)
    location.reload()
  }

  return (
    <div className="token-gate">
      <form className="token-gate-form" onSubmit={handleSubmit}>
        <div className="token-gate-title">Bruce needs an API token</div>
        <div className="token-gate-subtitle">
          This server requires authentication. Paste your API token to continue.
        </div>
        <input
          type="password"
          className="token-gate-input"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="API token"
          autoFocus
        />
        <button type="submit" className="token-gate-submit">
          Unlock
        </button>
      </form>
    </div>
  )
}
