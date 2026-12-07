// Shared request helper: adds the /api/v1 prefix and the JWT token

import i18n from '@/i18n'

// Mock backend instead of FastAPI: run with VITE_USE_MOCK=true (tests always use it)
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'

const TOKEN_KEY = 'token'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

// Backend error: HTTP status + "detail" field (see api.md, section Błędy)
export class ApiError extends Error {
  status: number

  constructor(status: number, detail: string) {
    super(detail)
    this.status = status
  }
}

// the request with the token; an error answer becomes an ApiError
async function send(path: string, options: RequestInit = {}): Promise<Response> {
  const headers = new Headers(options.headers)
  headers.set('Content-Type', 'application/json')
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const res = await fetch(`/api/v1${path}`, { ...options, headers })

  if (!res.ok) {
    const body = await res.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : i18n.t('errors.http', { status: res.status })
    throw new ApiError(res.status, detail)
  }
  return res
}

// A file from the backend (e.g. the CSV report). A plain link would not send the token, so the
// file is fetched and the page saves it. The name comes from Content-Disposition when given
export async function apiDownload(path: string): Promise<{ blob: Blob; filename: string | null }> {
  const res = await send(path)
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? null
  return { blob: await res.blob(), filename }
}

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await send(path, options)

  // 204 has no body (e.g. change-password)
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}
