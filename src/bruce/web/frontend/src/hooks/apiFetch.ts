// Thin fetch wrapper: attaches the stored API token (if any) as a Bearer
// header, and notifies a registered handler on 401 so App.tsx can show
// TokenGate. When no token is configured on the backend, routes never
// return 401, so this is a no-op for the existing loopback-only dev setup.

export const TOKEN_KEY = 'bruce_api_token'

let onUnauthorized: (() => void) | null = null

export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler
}

export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const token = localStorage.getItem(TOKEN_KEY)
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const res = await fetch(input, { ...init, headers })
  if (res.status === 401) onUnauthorized?.()
  return res
}
