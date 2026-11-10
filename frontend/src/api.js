// Every request the UI makes to the backend goes through this file, so no component ever
// touches fetch() or a URL. Function names and shapes follow contracts/openapi.yaml.
//
// VITE_USE_MOCK=true swaps in src/mock.js, which answers the same calls from the fixture
// events held in memory. That lets the whole UI be built and demoed before the backend's
// auth and RSVP endpoints exist. Flipping the flag is the only change needed to go live.

import { getToken, clearSession } from './auth.js'
import { ApiError } from './errors.js'

export { ApiError }
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true'
// `??` rather than `||` so that an explicitly empty VITE_API_BASE_URL means
// "same origin" instead of falling back to localhost. Nothing sets it empty
// today -- compose always passes a value and the Dockerfile defaults to one --
// so every current build is byte-identical either way.
//
// What it enables: building with an empty value makes requests relative
// (`/feed` rather than `http://host:8000/feed`), so one image works in every
// environment and the browser never crosses origins, which removes the need
// for CORS entirely. The Kubernetes deployment otherwise needs a separate
// image per environment with the backend address compiled in.
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000').replace(/\/$/, '')

/** "?q=fair&limit=50" from an object. null and undefined entries are left out, so a
 *  page can pass every filter it has and only the set ones travel. */
function queryString(params) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null) search.set(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

async function request(path, { method = 'GET', body, params } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  const res = await fetch(`${API_BASE_URL}${path}${queryString(params)}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (res.status === 204) return null
  const data = await res.json().catch(() => null)
  if (res.status === 401 && token) {
    // We sent a token and the backend rejected it (expired, or signed with another
    // secret). Drop it and start over at sign in. A 401 from /auth/login itself has no
    // token attached, so wrong-password errors still reach the form.
    clearSession()
    window.location.replace('/login')
  }
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? res.statusText)
  return data
}

// The real backend. One function per endpoint the frontend uses.
const real = {
  register: (email, username, password) =>
    request('/auth/register', { method: 'POST', body: { email, username, password } }),
  login: (email, password) => request('/auth/login', { method: 'POST', body: { email, password } }),
  getMe: () => request('/me'),
  // Change the account's handle. 409 when it is taken, 422 when it breaks the rules.
  changeUsername: (username) => request('/me', { method: 'PATCH', body: { username } }),
  // The onboarding questionnaire's answers (contracts/profile.schema.json). PUT replaces
  // the whole profile and, the first time, marks the account onboarded (GET /me).
  getMyProfile: () => request('/me/profile'),
  putMyProfile: (profile) => request('/me/profile', { method: 'PUT', body: profile }),
  // Scout: a few picks for today from the profile and the upcoming events, with a reason
  // each. One model call per user per day on the backend; the rest of the day is served
  // from its cache. 422 with an empty profile, 503 while no model is behind the gateway.
  scoutPicks: ({ count = 5 } = {}) => request('/me/picks', { method: 'POST', body: { count } }),
  getFeed: () => request('/feed'),
  getMyList: () => request('/me/rsvps'),

  // Friends. Mutual: one side asks, the other accepts. addFriend doubles as
  // "accept" when they already asked -- the response says which happened.
  searchUsers: (q) => request('/users/search', { params: { q } }),
  getFriends: () => request('/friends'),
  getFriendRequests: () => request('/friends/requests'),
  addFriend: (username) => request(`/friends/${encodeURIComponent(username)}`, { method: 'POST' }),
  // Unfriend, decline, or cancel: the same call, and 204 even when there was nothing.
  removeFriend: (username) => request(`/friends/${encodeURIComponent(username)}`, { method: 'DELETE' }),
  setRsvp: (id, status) => request(`/events/${id}/rsvp`, { method: 'POST', body: { status } }),
  deleteRsvp: (id) => request(`/events/${id}/rsvp`, { method: 'DELETE' }),
  recordInteraction: (id, action) => request(`/events/${id}/interaction`, { method: 'POST', body: { action } }),
  // Implicit signals (src/signals.js), batched and best-effort: a plain fetch rather
  // than request(), so a failure or an expired token mid-batch never throws or signs
  // the user out. `keepalive` lets the tab-hide flush outlive the page.
  postSignals: (signals, { keepalive = false } = {}) => {
    const token = getToken()
    if (!token || signals.length === 0) return Promise.resolve(null)
    return fetch(`${API_BASE_URL}/signals`, {
      method: 'POST',
      keepalive,
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ signals }),
    }).then(() => null, () => null)
  },
  // RAG: the backend retrieves the nearest event chunks and the model answers from them.
  // Returns { answer, events }: the EventCards the answer relied on, in the model's order.
  ask: (question) => request('/ask', { method: 'POST', body: { question } }),

  // The admin area. Every call needs the admin role; the backend answers 403 otherwise
  // (not 401, so the user is not signed out for opening a page that is not theirs).
  adminListEvents: (params) => request('/admin/events', { params }),
  adminGetEvent: (id) => request(`/admin/events/${id}`),
  adminCreateEvent: (body) => request('/admin/events', { method: 'POST', body }),
  adminModerateEvent: (id, body) => request(`/admin/events/${id}`, { method: 'PATCH', body }),
  // PUT replaces the whole set: send every override the event should have, not a delta.
  adminSetOverrides: (id, overrides) => request(`/admin/events/${id}/overrides`, { method: 'PUT', body: overrides }),
  adminClearOverrides: (id) => request(`/admin/events/${id}/overrides`, { method: 'DELETE' }),
  adminListSources: () => request('/admin/sources'),
  adminListUsers: () => request('/admin/users'),
  adminSetRole: (id, role) => request(`/admin/users/${id}`, { method: 'PATCH', body: { role } }),
}

// The mock is loaded only when the flag is on, so the fixture data never ships in a
// real build. `await` at the top level of a module is fine in every browser Vite targets.
const api = USE_MOCK ? await import('./mock.js') : real
export default api
