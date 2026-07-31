// Extracted from useVoiceEvents/useActionEvents/useAgentEvents, which each
// duplicated this verbatim -- now that all three need the identical token
// suffix, this is the natural point to share it instead of editing the
// same logic three times. Browsers can't set custom headers on a WS
// handshake, so the token travels as a query param instead.
import { TOKEN_KEY } from './apiFetch'

export function wsUrl(path: string): string {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  const token = localStorage.getItem(TOKEN_KEY)
  const suffix = token ? `?token=${encodeURIComponent(token)}` : ''
  return `${proto}//${location.host}${path}${suffix}`
}
