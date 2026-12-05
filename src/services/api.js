import { STORAGE_KEYS } from '../constants.js'
import { readStorage, removeStorage, writeStorage } from '../utils/storage.js'

/**
 * LaplyGo FastAPI client.
 *
 * Guest mode never imports a network request until one of these functions is
 * called, so localStorage-only usage keeps working exactly as before.
 *
 * Set VITE_API_URL (see .env.example) or pass a full URL to `request`.
 */

const DEFAULT_API_URL = 'http://localhost:8000/api/v1'

export const API_URL = (
  import.meta.env?.VITE_API_URL || DEFAULT_API_URL
).replace(/\/+$/, '')

let tokenCache = null

export class ApiError extends Error {
  constructor(message, { status = 0, code = '', details = null } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

export function getToken() {
  if (tokenCache !== null) return tokenCache
  const stored = readStorage(STORAGE_KEYS.apiToken, null)
  tokenCache = typeof stored === 'string' && stored ? stored : null
  return tokenCache
}

export function setToken(token) {
  tokenCache = typeof token === 'string' && token ? token : null
  if (tokenCache) writeStorage(STORAGE_KEYS.apiToken, tokenCache)
  else removeStorage(STORAGE_KEYS.apiToken)
}

export function clearToken() {
  setToken(null)
}

export function hasToken() {
  return Boolean(getToken())
}

function errorMessage(payload, fallback) {
  const detail = payload?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const first = detail[0]
    if (typeof first?.msg === 'string') {
      const field = Array.isArray(first.loc) ? first.loc.slice(1).join('.') : ''
      return field ? `${field}: ${first.msg}` : first.msg
    }
  }
  if (typeof detail?.message === 'string') return detail.message
  if (typeof payload?.message === 'string') return payload.message
  return fallback
}

function errorCode(payload) {
  return typeof payload?.detail?.code === 'string' ? payload.detail.code : ''
}

async function request(path, options = {}) {
  const {
    method = 'GET',
    body,
    auth = true,
    headers: extraHeaders = {},
    signal,
  } = options

  const headers = {
    Accept: 'application/json',
    ...extraHeaders,
  }
  const token = getToken()
  if (auth && token) headers.Authorization = `Bearer ${token}`

  const init = { method, headers, signal }
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(`${API_URL}${path}`, init)
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new ApiError('Could not reach the LaplyGo server.', { status: 0 })
  }

  const contentType = response.headers.get('content-type') || ''
  const payload = contentType.includes('application/json')
    ? await response.json().catch(() => null)
    : null

  if (!response.ok) {
    throw new ApiError(errorMessage(payload, 'Something went wrong.'), {
      status: response.status,
      code: errorCode(payload),
      details: payload,
    })
  }

  return payload
}

function queryString(params = {}) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value))
    }
  }
  const value = search.toString()
  return value ? `?${value}` : ''
}

function toIso(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return null
  return new Date(number).toISOString()
}

/** Convert one localStorage session record into the FastAPI payload. */
export function sessionToApi(session) {
  const isBreak = session?.type === 'break'
  const durationMs = Math.max(0, Math.round(Number(session?.durationMs) || 0))
  const seconds = Math.max(0, Math.round(durationMs / 1000))

  return {
    session_uuid: session.id,
    run_id: session.sessionId || session.id,
    session_type: isBreak ? 'break' : 'focus',
    mode: session.mode || 'stopwatch',
    activity_name: session.presetLabel || session.subject || (isBreak ? 'Break' : 'Focus'),
    activity_id: session.presetId || null,
    activity_emoji: session.presetEmoji || null,
    activity_color: session.presetColor || null,
    intention_note: session.intentionNote ?? session.intention_note ?? null,
    summary_note: session.summaryNote ?? session.summary_note ?? null,
    focused_seconds: isBreak ? 0 : seconds,
    break_seconds: isBreak ? seconds : 0,
    duration_ms: durationMs,
    session_date: session.date || null,
    started_at: toIso(session.startTime),
    completed_at: toIso(session.endTime),
    laps: Array.isArray(session.laps) ? session.laps : [],
  }
}

/** Convert a FastAPI session into the shape sanitizeSession() expects. */
export function apiSessionToFrontend(session) {
  const isBreak = session.session_type === 'break'
  const durationMs = Math.max(
    0,
    Math.round((isBreak ? session.break_seconds : session.focused_seconds) * 1000),
  )
  const completedAt = session.completed_at || new Date().toISOString()
  const startedAt =
    session.started_at ||
    new Date(new Date(completedAt).getTime() - durationMs).toISOString()
  const startTime = new Date(startedAt).getTime()
  const endTime = new Date(completedAt).getTime()

  return {
    id: session.session_uuid,
    sessionId: session.run_id || session.session_uuid,
    type: isBreak ? 'break' : 'focus',
    mode: session.mode || 'stopwatch',
    subject: session.activity_name,
    presetId: session.activity_id || (isBreak ? 'break' : 'general'),
    presetLabel: session.activity_name,
    presetEmoji: session.activity_emoji || '•',
    presetColor: session.activity_color || (isBreak ? '#f59e0b' : '#6366f1'),
    startTime: Number.isFinite(startTime) ? startTime : Date.now(),
    endTime: Number.isFinite(endTime) ? endTime : Date.now(),
    durationMs: durationMs || 1,
    date: session.session_date,
    intervalIndex: null,
    breakIndex: null,
    cumulativeMs: durationMs || 1,
    laps: Array.isArray(session.laps) ? session.laps : [],
  }
}

export const api = {
  // Auth
  async register({ email, password, displayName, timezone }) {
    const result = await request('/auth/register', {
      method: 'POST',
      auth: false,
      body: {
        email,
        password,
        display_name: displayName || null,
        timezone: timezone || 'UTC',
      },
    })
    setToken(result.access_token)
    return result
  },

  async login({ email, password }) {
    const result = await request('/auth/login', {
      method: 'POST',
      auth: false,
      body: { email, password },
    })
    setToken(result.access_token)
    return result
  },

  logout: clearToken,
  getToken,
  setToken,
  hasToken,

  // Profile
  me(signal) {
    return request('/me', { signal })
  },

  updatePreferences(preferences, signal) {
    return request('/me/preferences', {
      method: 'PATCH',
      body: preferences,
      signal,
    })
  },

  // Sessions
  listSessions({ limit = 100, offset = 0, ...filters } = {}, signal) {
    return request(`/sessions${queryString({ limit, offset, ...filters })}`, {
      signal,
    })
  },

  createSession(session, signal) {
    return request('/sessions', {
      method: 'POST',
      body: sessionToApi(session),
      signal,
    })
  },

  syncSessions(sessions, signal) {
    return request('/sessions/sync', {
      method: 'POST',
      body: {
        sessions: (Array.isArray(sessions) ? sessions : []).map(sessionToApi),
      },
      signal,
    })
  },

  deleteSession(sessionUuid) {
    return request(`/sessions/${encodeURIComponent(sessionUuid)}`, {
      method: 'DELETE',
    })
  },

  clearSessions() {
    return request('/sessions', { method: 'DELETE' })
  },

  // Studio, archive and analytics
  studioToday(signal) {
    return request('/studio/today', { signal })
  },

  archive({ limit = 30, offset = 0 } = {}, signal) {
    return request(`/archive${queryString({ limit, offset })}`, { signal })
  },

  analyticsSummary(signal) {
    return request('/analytics/summary', { signal })
  },

  // Billing (entitlements are applied only by the verified webhook)
  createCheckout({ planType, provider, successUrl, cancelUrl } = {}) {
    return request('/billing/checkout', {
      method: 'POST',
      body: {
        plan_type: planType,
        provider: provider || null,
        success_url: successUrl || null,
        cancel_url: cancelUrl || null,
      },
    })
  },
}

export default api
