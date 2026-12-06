// Every request the UI makes to the backend goes through this file, so no component ever
// touches fetch() or a URL. Function names and shapes follow contracts/openapi.yaml.
//
// VITE_USE_MOCK=true swaps in src/mock.js, which answers the same calls, with the same
// names and arguments, from the fixture events and this browser's localStorage. That
// lets the whole UI be built and demoed with no backend; flipping the flag is the only
// change needed to go live.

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
 *  page can pass every filter it has and only the set ones travel. An array repeats
 *  its key ("?category=arts&category=social"), which is how FastAPI reads a list. */
function queryString(params) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params ?? {})) {
    if (Array.isArray(value)) {
      for (const item of value) if (item !== undefined && item !== null) search.append(key, String(item))
    } else if (value !== undefined && value !== null) {
      search.set(key, String(value))
    }
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

// What a page shows when a call fails for a reason that is not the user's: the words
// every page can put on screen as they are (err.message), never the browser's "Failed
// to fetch" or the server's "Internal Server Error". `status` stays on the error for
// pages that word a case of their own (shell.js authError, social.js friendError).
export const NETWORK_MESSAGE = "Couldn't reach Yardbird. Check your connection and try again."
export const SERVER_MESSAGE = 'Something went wrong on our side. Try again in a moment.'

async function request(path, { method = 'GET', body, params } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let res
  try {
    res = await fetch(`${API_BASE_URL}${path}${queryString(params)}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    // Offline, the server down, or a 500 the browser reports as a CORS failure (the
    // backend's error page carries no CORS headers). Status 0: no answer at all.
    throw new ApiError(0, NETWORK_MESSAGE)
  }
  if (res.status === 204) return null
  const data = await res.json().catch(() => null)
  if (res.status === 401 && token) {
    // We sent a token and the backend rejected it (expired, or signed with another
    // secret). Drop it and start over at sign in. A 401 from /auth/login itself has no
    // token attached, so wrong-password errors still reach the form. Reloading the page
    // the user is on, signed out, lets RequireAuth send them to /login with it as the
    // place to come back to. The call never settles: the page is going away, and an
    // error shown meanwhile would only flash.
    clearSession()
    const { pathname, search, hash } = window.location
    window.location.replace(`${pathname}${search}${hash}`)
    return new Promise(() => {})
  }
  if (!res.ok) {
    const err = new ApiError(res.status, data?.detail ?? res.statusText)
    if (res.status >= 500) err.message = SERVER_MESSAGE
    throw err
  }
  return data
}

// The real backend. One function per endpoint the frontend uses.
const real = {
  register: (email, username, password) =>
    request('/auth/register', { method: 'POST', body: { email, username, password } }),
  login: (email, password) => request('/auth/login', { method: 'POST', body: { email, password } }),
  // The account, with `onboarded` and `incoming_requests` (friend requests waiting on
  // this user, for the Social tab's badge).
  getMe: () => request('/me'),
  // Change the account's handle. 409 when it is taken, 422 when it breaks the rules.
  changeUsername: (username) => request('/me', { method: 'PATCH', body: { username } }),
  // The stated preferences (contracts/profile.schema.json): picks and their less_
  // twins. PUT replaces the whole profile and, the first time, marks the account
  // onboarded (GET /me). 422 names each bad field in `detail[].path`.
  getMyProfile: () => request('/me/profile'),
  putMyProfile: (profile) => request('/me/profile', { method: 'PUT', body: profile }),
  // How Yardbird sees the user (TasteProfile): the written profile the assistant reads,
  // the tastes that move their feed, what is popular on campus. No model call.
  getMyTaste: () => request('/me/taste'),
  // The recap (Recap): what the user went to in a month ('YYYY-MM') or a year ('YYYY'),
  // the last finished month when `period` is left out. 422 for a period that does not
  // exist or has not started. `next.picks` are EventCards.
  getRecap: (period) => request('/me/recap', { params: { period } }),

  // The feed (FeedPage). With no params, Pecking Order's ranked list in one response,
  // each card with `score`, `match` and `reasons`. params: sort ('recommended' |
  // 'soonest'), limit and cursor (soonest only), category, subcategory and tag (a string
  // or an array of slugs).
  getFeed: (params) => request('/feed', { params }),
  getMyList: () => request('/me/rsvps'),
  // Plans ({events}, soonest first): the user's Going, Maybe and hearted events, and the
  // events their friends are going to.
  getMyPlans: () => request('/me/plans'),
  getFriendsPlans: () => request('/friends/plans'),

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
  // The assistant, one Chat turn (AskResult): status, answer, picks [{event, why, via}],
  // more {taste, question}, the plan it searched with, follow_ups. Never 502/503: with
  // no model it answers status 'no_model'. 429 when asking too quickly. `history` is the
  // last turns ({role, text, event_ids?}, oldest first); `previous_plan` the last
  // answer's plan; replan: false applies previous_plan as sent (a removed filter chip).
  ask: ({ question, history = [], previous_plan = null, replan = true } = {}) =>
    request('/ask', { method: 'POST', body: { question, history, previous_plan, replan } }),
  // The daily picks pop-up (DailyPicks). GET never calls the model; POST makes today's
  // picks when there are none (refresh: true asks for a new set, 3 a day, then 429) and
  // falls back to the feed's top, mode 'fallback', with no model. /seen answers 204.
  getDailyPicks: () => request('/me/picks'),
  makeDailyPicks: ({ count = 3, refresh = false } = {}) => request('/me/picks', { method: 'POST', body: { count, refresh } }),
  markDailyPicksSeen: () => request('/me/picks/seen', { method: 'POST' }),

  // Notifications (NotificationSettings): the daily email (opt-in) and WhatsApp, the
  // assistant as a chatbot and RSVP reminders. PUT sends only what changes. The link is a
  // code the user sends from their phone ("LINK K7M2QX"); 503 when WhatsApp isn't set up.
  getNotifications: () => request('/me/notifications'),
  putNotifications: (changes) => request('/me/notifications', { method: 'PUT', body: changes }),
  makeWhatsAppLink: () => request('/me/whatsapp/link', { method: 'POST' }),
  unlinkWhatsApp: () => request('/me/whatsapp', { method: 'DELETE' }),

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
