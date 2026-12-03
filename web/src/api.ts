// The dashboard's only way to the server: typed calls to monivahti/api.py.
// The types mirror what the Python side returns; if one changes, change the other.

export type Run = {
  id: number
  watch: string
  started_at: string
  status: 'new' | 'seen' | 'no_match' | 'unchanged' | 'no_data' | 'skipped' | 'error'
  detail: string
}

export type SavedWatch = {
  name: string
  toml: string
  updated_at: string
  events: number
  last_run: Run | null
}

export type WatchEvent = {
  id: number
  watch: string
  record: Record<string, unknown>
  reason: string
  created_at: string
}

export type Location = {
  lat: number
  lon: number
  place: string
  country: string
  updated_at: string
}

export type Check = {
  record: Record<string, unknown>
  matched: boolean
  reason: string
  seen: boolean | null // null: didn't match, so not looked up
}

export type Trace = {
  source: string | null
  records: Record<string, unknown>[]
  checks: Check[]
  status: 'ok' | 'no_data' | 'error'
  stage: 'source' | 'extract' | 'condition' | null
  error: string
}

/** An error the server explained: `message` is its `detail`, shown to the user as is. */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

const TOKEN_KEY = 'monivahti-token'

/** Fired on window when the server says 401, so the app can ask for the token. */
export const UNAUTHORIZED = 'monivahti:unauthorized'

// The token (if the server needs one) lives in this browser only. Storage can be unavailable
// (private modes, some embedded views), so every access is guarded.
export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) ?? ''
  } catch {
    return ''
  }
}

export function setToken(token: string) {
  try {
    localStorage.setItem(TOKEN_KEY, token)
  } catch {
    // nothing to do: the token then lasts until the page is closed
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (response.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED))
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`
    try {
      const detail = (await response.json()).detail
      // FastAPI's own validation errors are a list; ours are a sentence.
      message = typeof detail === 'string' ? detail : JSON.stringify(detail)
    } catch {
      // not JSON: keep the status line
    }
    throw new ApiError(response.status, message)
  }
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T)
}

export const api = {
  watches: () => call<SavedWatch[]>('GET', '/api/watches'),
  watch: (name: string) => call<SavedWatch>('GET', `/api/watches/${encodeURIComponent(name)}`),
  save: (toml: string, replaces: string | null) =>
    call<SavedWatch>('POST', '/api/watches', { toml, replaces }),
  remove: (name: string) => call<void>('DELETE', `/api/watches/${encodeURIComponent(name)}`),
  tryIt: (toml: string) => call<Trace>('POST', '/api/try', { toml }),
  location: () => call<Location | null>('GET', '/api/location'),
  runs: (watch?: string) =>
    call<Run[]>('GET', `/api/runs?limit=20${watch ? `&watch=${encodeURIComponent(watch)}` : ''}`),
  events: (watch?: string) =>
    call<WatchEvent[]>(
      'GET',
      `/api/events?limit=100${watch ? `&watch=${encodeURIComponent(watch)}` : ''}`,
    ),
}
