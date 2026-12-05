import { api, apiSessionToFrontend, hasToken } from './api.js'

/**
 * Optional real-cloud adapter for useCloudSync().
 *
 * It intentionally mirrors `src/utils/cloudSync.js` so the app can switch to the
 * FastAPI backend by changing one import in `src/hooks/useCloudSync.js`:
 *
 *   import { pullCloud, pushCloud, clearCloudHistory } from '../services/cloudSyncApi.js'
 *
 * Guest mode never reaches these functions because useCloudSync only calls them
 * when a user is signed in.
 */

const PAGE_SIZE = 500
const MAX_PAGES = 10

async function pullAllSessions() {
  const sessions = []
  let offset = 0

  for (let page = 0; page < MAX_PAGES; page += 1) {
    const result = await api.listSessions({ limit: PAGE_SIZE, offset })
    const items = Array.isArray(result?.items) ? result.items : []
    sessions.push(...items.map(apiSessionToFrontend))

    offset += items.length
    if (!items.length || offset >= Number(result?.total || 0)) break
  }

  return sessions
}

export async function pullCloud(userId) {
  if (!userId || !hasToken()) return null

  const sessions = await pullAllSessions()
  return {
    sessions,
    settings: null,
    presets: [],
    updatedAt: Date.now(),
  }
}

export async function pushCloud(userId, payload) {
  if (!userId) return { ok: false, error: 'No account selected.' }
  if (!hasToken()) {
    return { ok: false, error: 'Sign in to LaplyGo cloud sync first.' }
  }

  try {
    const result = await api.syncSessions(payload?.sessions)
    return {
      ok: true,
      updatedAt: Date.now(),
      created: result?.created ?? 0,
      duplicates: result?.duplicates ?? 0,
      errors: result?.errors ?? 0,
    }
  } catch (error) {
    return { ok: false, error: error?.message || 'Cloud sync failed.' }
  }
}

export async function clearCloudHistory(userId) {
  if (!userId) return { ok: false }
  if (!hasToken()) return { ok: false, error: 'Sign in first.' }

  try {
    await api.clearSessions()
    return { ok: true, updatedAt: Date.now() }
  } catch (error) {
    return { ok: false, error: error?.message || 'Could not clear cloud history.' }
  }
}
