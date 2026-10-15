// MOCK backend. Used only when VITE_USE_MOCK=true (see api.js); never in a real build.
//
// A local stand-in for every backend endpoint the frontend calls, so the whole app runs
// with no backend at all. It doubles as a reference for the backend: each function does
// what frontend/BACKEND_NEEDS.md asks of the real endpoint named above it.
//
// Events come from contracts/fixtures/events.json. Accounts, saved events, and hidden
// events are kept per user in this browser's localStorage, so they survive a reload the
// way real data would. Clearing the site's data starts over.
//
// Deliberate differences from the real backend, so a demo never looks empty or broken:
// - Discover is soonest first instead of ranked, and past fixture events are still shown.
// - Passwords sit in plain text in localStorage. Use made-up accounts only.
// - The user is identified by the email saved next to the token, not by the token itself.

import { ApiError } from './errors.js'
import { getEmail, getToken } from './auth.js'
import { prettySourceId } from './format.js'
import fixtures from '../../contracts/fixtures/events.json'

const DELAY_MS = import.meta.env.MODE === 'test' ? 0 : 300 // visible loading states; instant tests
const STORAGE_KEY = 'yardbird.mock'

const sleep = () => new Promise((resolve) => setTimeout(resolve, DELAY_MS))

/**
 * Fixture event (contracts/event.schema.json) -> EventCard (contracts/openapi.yaml).
 * Mirrors to_event_card() in backend/app/main.py, plus the fields BACKEND_NEEDS.md asks
 * for. Ids are 1-based positions, like the backend's SERIAL column after a fresh ingest.
 */
function toEventCard(event, index) {
  return {
    id: index + 1,
    title: event.title,
    description: event.description ?? null,
    category: event.category ?? null,
    start_time: event.start_time,
    end_time: event.end_time ?? null,
    location_name: event.location?.name ?? null,
    image_url: event.image_url ?? null,
    source_id: event.source_id,
    rsvp_url: event.rsvp_url ?? null,
    rsvp_status: 'none',
    // Requested additions (BACKEND_NEEDS.md). The UI treats each as optional.
    organizer: prettySourceId(event.source_id),
    location_address: event.location?.address ?? null,
    source_url: event.source_url,
    tags: event.tags ?? [],
    // Synthetic text so the panel's sections can be seen. Real `audience` comes from the
    // extractor's LLM; real `why_for_you` from the backend with the user's history.
    audience: event.tags?.length ? `Anyone into ${event.tags.slice(0, 3).join(', ')}.` : null,
    why_for_you: `Mock: you have liked ${prettySourceId(event.source_id)} events before, and this one is the same kind.`,
  }
}

const events = fixtures.map(toEventCard)
const byStartTime = (a, b) => new Date(a.start_time) - new Date(b.start_time)

// What the real backend keeps in Postgres, kept here in localStorage instead:
//   users: { email: password }                                   (the users table)
//   lists: { email: { rsvps: { eventId: 'going' | 'interested' }, (the rsvps table)
//                     hidden: [eventId],                         (latest interaction is a dislike)
//                     liked: { eventId: true } } }               (latest interaction is a like)
const db = load()

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY))
    if (saved?.users && saved?.lists) return saved
  } catch {
    // Storage blocked or unreadable: start empty.
  }
  return { users: {}, lists: {} }
}

function persist() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(db))
  } catch {
    // Storage blocked: keep working in memory for this page.
  }
}

/** The signed-in user's saved and hidden events. 401 when nobody is signed in. */
function currentList() {
  const email = getToken() && getEmail()
  if (!email) throw new ApiError(401, 'Not signed in.')
  db.lists[email] ??= { rsvps: {}, hidden: [] }
  db.lists[email].liked ??= {} // lists saved before "I'm interested" existed
  return db.lists[email]
}

function find(id) {
  const event = events.find((e) => e.id === Number(id))
  if (!event) throw new ApiError(404, 'No event with this id.')
  return event
}

function withStatus(event, list) {
  return { ...event, rsvp_status: list.rsvps[event.id] ?? 'none', liked: Boolean(list.liked[event.id]) }
}

function checkCredentials(email, password) {
  if (!email.includes('@')) throw new ApiError(422, 'Enter a valid email address.')
  if (password.length < 8) throw new ApiError(422, 'Password must be at least 8 characters.')
}

/** POST /auth/register */
export async function register(email, password) {
  await sleep()
  email = email.toLowerCase() // the backend treats emails case-insensitively
  checkCredentials(email, password)
  if (Object.hasOwn(db.users, email)) throw new ApiError(409, 'An account with this email already exists')
  db.users[email] = password
  persist()
  return { token: `mock-token-for-${email}` }
}

/** POST /auth/login */
export async function login(email, password) {
  await sleep()
  email = email.toLowerCase()
  checkCredentials(email, password)
  if (!Object.hasOwn(db.users, email) || db.users[email] !== password) {
    throw new ApiError(401, 'Invalid email or password')
  }
  return { token: `mock-token-for-${email}` }
}

/** GET /feed */
export async function getFeed() {
  await sleep()
  const list = currentList()
  const visible = events.filter((e) => !list.hidden.includes(e.id)).sort(byStartTime)
  return { events: visible.map((e) => withStatus(e, list)), next_cursor: null }
}

/** GET /me/rsvps */
export async function getMyList() {
  await sleep()
  const list = currentList()
  return events
    .filter((e) => list.rsvps[e.id])
    .sort(byStartTime)
    .map((e) => withStatus(e, list))
}

/** POST /events/{id}/rsvp with body {status: "going" | "interested"} */
export async function setRsvp(id, status = 'going') {
  await sleep()
  const list = currentList()
  find(id)
  if (status !== 'going' && status !== 'interested') throw new ApiError(422, 'status must be going or interested.')
  list.rsvps[id] = status // one entry per user and event: saving again overwrites it
  persist()
  return null
}

/** DELETE /events/{id}/rsvp */
export async function deleteRsvp(id) {
  await sleep()
  const list = currentList()
  find(id)
  delete list.rsvps[id] // succeeds whether or not there was one
  persist()
  return null
}

/** POST /events/{id}/interaction with body {action: "like" | "dislike" | "skip"} */
export async function recordInteraction(id, action) {
  await sleep()
  const list = currentList()
  find(id)
  // The real backend appends a row to `interactions` for the recommender. The mock keeps
  // only what is visible, which follows the latest signal: `liked` while it is a like,
  // hidden while it is a dislike (a later like or skip, Undo, brings the event back).
  if (action === 'like') list.liked[id] = true
  else delete list.liked[id]
  list.hidden = list.hidden.filter((h) => h !== Number(id))
  if (action === 'dislike') list.hidden.push(Number(id))
  persist()
  return null
}
