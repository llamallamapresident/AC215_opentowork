// MOCK backend. Used only when VITE_USE_MOCK=true (see api.js); never in a real build.
//
// A local stand-in for every backend endpoint the frontend calls, so the whole app runs
// with no backend at all. It doubles as a reference for the backend: each function does
// what frontend/BACKEND_NEEDS.md asks of the real endpoint named above it.
//
// Events come from contracts/fixtures/events.json. Accounts, saved events, hidden
// events, and everything an admin changes are kept in this browser's localStorage, so
// they survive a reload the way real data would. Clearing the site's data starts over.
//
// Admin: an account whose email starts with "admin" (say admin@college.edu) has the
// admin role. That stands in for the real backend's ADMIN_EMAILS. Roles an admin
// changes on /admin/users stick. Overrides, hidden and duplicate marks, and events
// added by hand change what getFeed() and getMyList() return, as on the backend.
//
// Deliberate differences from the real backend, so a demo never looks empty or broken:
// - The feed is soonest first instead of ranked, and past fixture events are still shown.
// - Passwords sit in plain text in localStorage. Use made-up accounts only.
// - The user is identified by the email saved next to the token, not by the token itself.

import { ApiError } from './errors.js'
import { getEmail, getToken } from './auth.js'
import { prettySourceId, prettyTag } from './format.js'
import fixtures from '../../contracts/fixtures/events.json'
import taxonomy from '../../contracts/taxonomy.json'

const DELAY_MS = import.meta.env.MODE === 'test' ? 0 : 300 // visible loading states; instant tests
const STORAGE_KEY = 'yardbird.mock'
const CATEGORIES = ['career', 'social', 'academic', 'other']
// The fields an admin may override (db.OVERRIDABLE_FIELDS), and exactly the fields of a ManualEvent.
const EDITABLE = [
  'title', 'description', 'category', 'start_time', 'end_time',
  'location_name', 'location_address', 'location_lat', 'location_lng',
  'image_url', 'rsvp_url', 'source_url',
]
const MANUAL_ID_BASE = 1000 // ids of events added by hand start here, clear of the fixtures

const sleep = () => new Promise((resolve) => setTimeout(resolve, DELAY_MS))

/**
 * Fixture event (contracts/event.schema.json) -> the flat row the backend's events
 * table holds. Ids are 1-based positions, like the backend's SERIAL column after a
 * fresh ingest.
 */
function toRow(event, index) {
  return {
    id: index + 1,
    source_id: event.source_id,
    external_id: event.external_id,
    source_url: event.source_url,
    title: event.title,
    description: event.description ?? null,
    category: event.category ?? null,
    start_time: event.start_time,
    end_time: event.end_time ?? null,
    location_name: event.location?.name ?? null,
    location_address: event.location?.address ?? null,
    location_lat: event.location?.lat ?? null,
    location_lng: event.location?.lng ?? null,
    image_url: event.image_url ?? null,
    rsvp_url: event.rsvp_url ?? null,
    tags: event.tags ?? [],
    extracted_at: event.extracted_at,
    confidence: event.confidence ?? null,
  }
}

const fixtureRows = fixtures.map(toRow)
const byStartTime = (a, b) => new Date(a.start_time) - new Date(b.start_time) || a.id - b.id

// What the real backend keeps in Postgres, kept here in localStorage instead:
//   users: { email: password }                         the users table; ids are insertion order
//   lists: { email: { rsvps: { eventId: 'going' | 'interested' },   the rsvps table
//                     hidden: [eventId],                 latest interaction is a dislike
//                     liked: { eventId: true } } }       latest interaction is a like
//   usernames: { email: username }                      users.username, set at registration
//   friendships: { 'a@x b@y': { status, requested_by } }  one entry per pair, emails sorted
//   roles: { email: 'user' | 'admin' }                 only the accounts whose role an admin changed
//   profiles: { email: profile }                        users.profile (contracts/profile.schema.json)
//   onboarded: { email: iso }                           users.onboarded_at: set by the first PUT /me/profile
//   admin: { overrides: { eventId: {...} },            events.admin_overrides
//            hidden: [eventId],                        events.hidden
//            duplicates: { eventId: otherId },         events.duplicate_of
//            updated: { eventId: iso },                events.admin_updated_at
//            manual: [row] }                           the rows with source_id "manual"
const db = load()

function load() {
  let saved = null
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY))
  } catch {
    // Storage blocked or unreadable: start empty.
  }
  const data = saved?.users && saved?.lists ? saved : { users: {}, lists: {} }
  // Blobs saved before the admin area existed lack these.
  data.usernames ??= {} // blobs saved before usernames existed
  data.friendships ??= {} // blobs saved before friends existed
  data.roles ??= {}
  data.profiles ??= {}
  data.onboarded ??= {}
  data.signals ??= [] // implicit signals (POST /signals), newest last, capped
  data.admin ??= {}
  for (const [key, empty] of Object.entries({ overrides: {}, hidden: [], duplicates: {}, updated: {}, manual: [] })) {
    data.admin[key] ??= empty
  }
  for (const list of Object.values(data.lists)) {
    // Lists saved before "I'm interested" existed lack `liked`; for a while it was an array.
    if (Array.isArray(list.liked)) list.liked = Object.fromEntries(list.liked.map((id) => [id, true]))
    list.liked ??= {}
  }
  return data
}

function persist() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(db))
  } catch {
    // Storage blocked: keep working in memory for this page.
  }
}

// -- who is asking --------------------------------------------------------------

/** The mock's ADMIN_EMAILS: "admin..." addresses are admins, unless an admin changed that. */
function roleOf(email) {
  return db.roles[email] ?? (email.startsWith('admin') ? 'admin' : 'user')
}

/** The users table as User rows, oldest first. Ids are insertion order, like a SERIAL column. */
function userRows() {
  return Object.keys(db.users).map((email, i) => ({
    id: i + 1,
    email,
    // Accounts made before usernames existed fall back to the email's local part,
    // the same shape migration 0018 backfills with.
    username: db.usernames[email] ?? email.split('@')[0].replace(/[^a-z0-9_]/g, '').slice(0, 20),
    role: roleOf(email),
    onboarded: Object.hasOwn(db.onboarded, email),
  }))
}

/** The signed-in account. 401 when nobody is signed in or the account does not exist. */
function currentUser() {
  const email = getToken() && getEmail()
  const user = email && userRows().find((u) => u.email === email)
  if (!user) throw new ApiError(401, 'Not signed in.')
  return user
}

/** The signed-in admin. 403, never 401, for a signed-in user without the role. */
function requireAdmin() {
  const user = currentUser()
  if (user.role !== 'admin') throw new ApiError(403, 'Admin access required')
  return user
}

/** The signed-in user's saved, hidden, and liked events. 401 when nobody is signed in. */
function currentList() {
  const email = getToken() && getEmail()
  if (!email) throw new ApiError(401, 'Not signed in.')
  db.lists[email] ??= { rsvps: {}, hidden: [], liked: {} }
  return db.lists[email]
}
function checkCredentials(email, password) {
  if (!email.includes('@')) throw new ApiError(422, 'Enter a valid email address.')
  if (password.length < 8) throw new ApiError(422, 'Password must be at least 8 characters.')
}

// -- events ---------------------------------------------------------------------

/** Every stored row: the fixtures, then the events added by hand. */
const allRows = () => [...fixtureRows, ...db.admin.manual]

function rowOr404(id) {
  const row = allRows().find((r) => r.id === Number(id))
  if (!row) throw new ApiError(404, 'No event with this id.')
  return row
}

/** A row with the admin's overrides applied: the backend's events_effective view. A
 *  key that is present wins, even when its value is null. */
const effective = (row) => ({ ...row, ...(db.admin.overrides[row.id] ?? {}) })
const isHidden = (id) => db.admin.hidden.includes(id)
const duplicateOf = (id) => db.admin.duplicates[id] ?? null
const hasOverrides = (id) => Object.keys(db.admin.overrides[id] ?? {}).length > 0
/** Not over yet. An event with no end time is over once it starts. */
const isUpcoming = (e) => new Date(e.end_time ?? e.start_time).getTime() >= Date.now()

/**
 * Effective row -> EventCard (contracts/openapi.yaml). Mirrors to_event_card() in
 * backend/app/main.py, plus the fields BACKEND_NEEDS.md asks for.
 */
function toEventCard(e) {
  return {
    id: e.id,
    title: e.title,
    description: e.description,
    category: e.category,
    start_time: e.start_time,
    end_time: e.end_time,
    location_name: e.location_name,
    image_url: e.image_url,
    source_id: e.source_id,
    rsvp_url: e.rsvp_url,
    rsvp_status: 'none',
    going_count: 0, // withStatus fills in the real count and the friends; see below
    friends_going: [],
    reason: null, // the real feed sets these (why the card is where it is); getFeed below pretends
    reasons: [],
    // Requested additions (BACKEND_NEEDS.md). The UI treats each as optional.
    organizer: prettySourceId(e.source_id),
    location_address: e.location_address,
    location_lat: e.location_lat,
    location_lng: e.location_lng,
    source_url: e.source_url,
    tags: e.tags,
    // Synthetic text so the panel's sections can be seen. Real `audience` comes from the
    // extractor's LLM; real `why_for_you` from the backend with the user's history.
    audience: e.tags.length ? `Anyone into ${e.tags.slice(0, 3).join(', ')}.` : null,
    why_for_you: `Mock: you have liked ${prettySourceId(e.source_id)} events before, and this one is the same kind.`,
  }
}

/** Row -> AdminEvent (contracts/openapi.yaml). Mirrors to_admin_event() in backend/app/main.py. */
function toAdminEvent(row) {
  const overrides = db.admin.overrides[row.id] ?? {}
  const lists = Object.values(db.lists)
  return {
    ...effective(row),
    hidden: isHidden(row.id),
    duplicate_of: duplicateOf(row.id),
    overrides,
    // The scraped value behind each override, so the UI can show what changed.
    scraped: Object.fromEntries(Object.keys(overrides).map((field) => [field, row[field]])),
    admin_updated_at: db.admin.updated[row.id] ?? null,
    stats: {
      likes: lists.filter((l) => l.liked[row.id]).length,
      dislikes: lists.filter((l) => l.hidden.includes(row.id)).length,
      rsvps: lists.filter((l) => l.rsvps[row.id]).length,
    },
  }
}

/** The per-user fields of an EventCard: the list status, and "I'm interested" (liked),
 *  plus the headcount, which is the same for everyone. The mock keeps one list per
 *  account, so the count is how many of them say `going`. */
const goingCount = (eventId) =>
  Object.values(db.lists).filter((l) => l.rsvps?.[eventId] === 'going').length

const withStatus = (card, list) => ({
  ...card,
  rsvp_status: list.rsvps[card.id] ?? 'none',
  liked: Boolean(list.liked[card.id]),
  going_count: goingCount(card.id),
  friends_going: friendsGoing(card.id),
})

/** The caller's friends who are going, as the backend's lateral join returns them. */
function friendsGoing(eventId) {
  const email = getToken() && getEmail()
  if (!email) return []
  return friendEmails(email)
    .filter((other) => db.lists[other]?.rsvps?.[eventId] === 'going')
    .map(asFriend)
    .filter(Boolean)
    .sort((a, b) => a.username.localeCompare(b.username))
}

/** Record that an admin touched an event, and save. */
function touch(id) {
  db.admin.updated[id] = new Date().toISOString()
  persist()
}

/** What event.schema.json would say about a record. 422 with FastAPI-shaped entries. */
function validateEvent(record) {
  const errors = []
  const bad = (field, msg) => errors.push({ loc: ['body', field], msg })
  const isUrl = (v) => typeof v === 'string' && /^[a-z][a-z0-9+.-]*:\S+$/i.test(v)
  const isTime = (v) => typeof v === 'string' && !Number.isNaN(Date.parse(v))

  if (typeof record.title !== 'string' || record.title.trim() === '') bad('title', 'title must be a non-empty string')
  if (!isTime(record.start_time)) bad('start_time', 'start_time must be an ISO 8601 date-time')
  if (record.end_time != null && !isTime(record.end_time)) bad('end_time', 'end_time must be an ISO 8601 date-time or null')
  if (record.description != null && typeof record.description !== 'string') bad('description', 'description must be a string')
  if (record.category != null && !CATEGORIES.includes(record.category)) bad('category', `category must be one of ${CATEGORIES.join(', ')}`)
  for (const [field, limit] of [['location_lat', 90], ['location_lng', 180]]) {
    const v = record[field]
    if (v != null && (typeof v !== 'number' || Number.isNaN(v) || Math.abs(v) > limit)) {
      bad(field, `${field} must be a number between -${limit} and ${limit}`)
    }
  }
  if (!isUrl(record.source_url)) bad('source_url', 'source_url must be a URL')
  for (const field of ['image_url', 'rsvp_url']) {
    if (record[field] != null && !isUrl(record[field])) bad(field, `${field} must be a URL or null`)
  }
  if (errors.length) throw new ApiError(422, errors)
}

/** 422 for keys the body may not carry, like the backend's `extra="forbid"`. */
function rejectUnknownKeys(body) {
  const unknown = Object.keys(body).filter((key) => !EDITABLE.includes(key))
  if (unknown.length) {
    throw new ApiError(422, unknown.map((key) => ({ loc: ['body', key], msg: 'Extra inputs are not permitted' })))
  }
}

// -- auth -----------------------------------------------------------------------

/** POST /auth/register */
export async function register(email, username, password) {
  await sleep()
  email = email.toLowerCase() // the backend treats emails case-insensitively
  username = String(username ?? '').trim().toLowerCase()
  checkCredentials(email, password)
  // The same rule as the backend (USERNAME_PATTERN in app/main.py) and the same
  // reserved list, so the mock refuses what the real API would refuse.
  if (!/^[a-z0-9_]{3,20}$/.test(username)) {
    throw new ApiError(422, 'Username must be 3 to 20 characters: lowercase letters, digits or underscore.')
  }
  if (RESERVED_USERNAMES.has(username)) throw new ApiError(422, 'That username is reserved')
  if (Object.hasOwn(db.users, email)) throw new ApiError(409, 'An account with this email already exists')
  if (Object.values(db.usernames).includes(username)) throw new ApiError(409, 'That username is taken')
  db.users[email] = password
  db.usernames[email] = username
  persist()
  return { token: `mock-token-for-${email}` }
}

// -- friends ---------------------------------------------------------------------
//
// The real backend keeps one row per pair; the mock keeps the same shape in
// db.friendships, keyed by the two emails joined with a space, lower first.

const pairKey = (a, b) => (a < b ? `${a} ${b}` : `${b} ${a}`)

function friendEmails(email) {
  return Object.entries(db.friendships)
    .filter(([key, f]) => f.status === 'accepted' && key.split(' ').includes(email))
    .map(([key]) => key.split(' ').find((e) => e !== email))
}

const asFriend = (email) => {
  const rows = userRows()
  const row = rows.find((u) => u.email === email)
  return row ? { id: row.id, username: row.username } : null
}

/** GET /users/search */
export async function searchUsers(q) {
  await sleep()
  const me = currentUser()
  const prefix = String(q ?? '').trim().toLowerCase()
  return userRows()
    .filter((u) => u.email !== me.email && u.username.startsWith(prefix))
    .map((u) => {
      const f = db.friendships[pairKey(me.email, u.email)]
      return {
        id: u.id,
        username: u.username,
        friendship: f?.status ?? 'none',
        direction: f ? (f.requested_by === me.email ? 'outgoing' : 'incoming') : null,
      }
    })
}

/** GET /friends */
export async function getFriends() {
  await sleep()
  const me = currentUser()
  return friendEmails(me.email).map(asFriend).filter(Boolean).sort((a, b) => a.username.localeCompare(b.username))
}

/** GET /friends/requests */
export async function getFriendRequests() {
  await sleep()
  const me = currentUser()
  const out = { incoming: [], outgoing: [] }
  for (const [key, f] of Object.entries(db.friendships)) {
    const emails = key.split(' ')
    if (f.status !== 'pending' || !emails.includes(me.email)) continue
    const them = asFriend(emails.find((e) => e !== me.email))
    if (them) out[f.requested_by === me.email ? 'outgoing' : 'incoming'].push(them)
  }
  return out
}

/** POST /friends/{username}: ask, or accept when they already asked. */
export async function addFriend(username) {
  await sleep()
  const me = currentUser()
  const them = userRows().find((u) => u.username === String(username).toLowerCase())
  if (!them) throw new ApiError(404, 'No account with this username')
  if (them.email === me.email) throw new ApiError(422, 'You cannot add yourself')

  const key = pairKey(me.email, them.email)
  const existing = db.friendships[key]
  if (!existing) {
    db.friendships[key] = { status: 'pending', requested_by: me.email }
    persist()
    return { username: them.username, status: 'pending' }
  }
  if (existing.status === 'accepted') throw new ApiError(409, 'already friends')
  if (existing.requested_by === me.email) throw new ApiError(409, 'already asked')
  existing.status = 'accepted'
  persist()
  return { username: them.username, status: 'accepted' }
}

/** DELETE /friends/{username}: unfriend, decline or cancel. */
export async function removeFriend(username) {
  await sleep()
  const me = currentUser()
  const them = userRows().find((u) => u.username === String(username).toLowerCase())
  if (!them) throw new ApiError(404, 'No account with this username')
  delete db.friendships[pairKey(me.email, them.email)]
  persist()
  return null
}

/** PATCH /me */
export async function changeUsername(username) {
  await sleep()
  const user = currentUser() // 401 when signed out
  username = String(username ?? '').trim().toLowerCase()
  if (!/^[a-z0-9_]{3,20}$/.test(username)) {
    throw new ApiError(422, 'Username must be 3 to 20 characters: lowercase letters, digits or underscore.')
  }
  if (RESERVED_USERNAMES.has(username)) throw new ApiError(422, 'That username is reserved')
  // Taken by somebody else; keeping your own is a no-op, as in the backend.
  const owner = Object.entries(db.usernames).find(([, name]) => name === username)
  if (owner && owner[0] !== user.email) throw new ApiError(409, 'That username is taken')
  db.usernames[user.email] = username
  persist()
  return { ...user, username }
}

const RESERVED_USERNAMES = new Set([
  'admin', 'administrator', 'yardbird', 'support', 'help', 'api', 'root',
  'me', 'you', 'staff', 'moderator', 'mod', 'official', 'system', 'team',
])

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

/** GET /me */
export async function getMe() {
  await sleep()
  return currentUser()
}

// -- the profile: the onboarding questionnaire's answers ------------------------

// The taxonomy's slugs by kind, for the check the backend makes too: a topic slug the
// taxonomy lacks is a 422. Sources are not checked, since targets come and go.
const TOPIC_SLUGS = {
  categories: new Set(taxonomy.categories.map((c) => c.slug)),
  subcategories: new Set(taxonomy.categories.flatMap((c) => c.subcategories.map((s) => s.slug))),
  tags: new Set(taxonomy.general.map((t) => t.slug)),
}
// contracts/profile.schema.json: each list's maxItems, each text's maxLength.
const PROFILE_LISTS = { categories: 10, subcategories: 20, tags: 20, sources: 20, interests: 10, avoid: 10 }
const PROFILE_TEXTS = { about: 300, looking_for: 300, availability: 200 }

/** The schema, applied the way the backend's validator would: every problem listed, 422. */
function checkProfile(body) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    throw new ApiError(422, [{ path: [], message: 'Profile must be an object' }])
  }
  const errors = []
  const bad = (field, message) => errors.push({ path: [field], message })
  for (const key of Object.keys(body)) {
    if (!(key in PROFILE_LISTS) && !(key in PROFILE_TEXTS)) bad(key, 'Additional properties are not allowed')
  }
  for (const [key, max] of Object.entries(PROFILE_LISTS)) {
    const list = body[key]
    if (list === undefined) continue
    if (!Array.isArray(list) || list.some((item) => typeof item !== 'string' || item === '')) {
      bad(key, 'must be a list of non-empty strings')
      continue
    }
    if (list.length > max) bad(key, `at most ${max} items`)
    if (new Set(list).size !== list.length) bad(key, 'has duplicates')
    for (const slug of list) {
      if (TOPIC_SLUGS[key] && !TOPIC_SLUGS[key].has(slug)) bad(key, `${slug} is not in the taxonomy`)
    }
  }
  for (const [key, max] of Object.entries(PROFILE_TEXTS)) {
    const text = body[key]
    if (text === undefined) continue
    if (typeof text !== 'string') bad(key, 'must be a string')
    else if (text.length > max) bad(key, `at most ${max} characters`)
  }
  if (errors.length) throw new ApiError(422, errors)
}

/** GET /me/profile */
export async function getMyProfile() {
  await sleep()
  const { email } = currentUser()
  return structuredClone(db.profiles[email] ?? {})
}

/** PUT /me/profile: replaces the whole profile. The first save, even {}, marks the
 *  account onboarded (GET /me), which is what Skip on the questionnaire sends. */
export async function putMyProfile(body) {
  await sleep()
  const { email } = currentUser()
  checkProfile(body)
  db.profiles[email] = structuredClone(body)
  db.onboarded[email] ??= new Date().toISOString()
  persist()
  return structuredClone(body)
}

// Words in a profile that say nothing about an event.
const SCOUT_STOP = new Set(['and', 'the', 'for', 'with', 'that', 'this', 'from', 'new', 'student', 'year', 'like',
  'want', 'meet', 'people', 'events', 'event', 'about', 'into', 'also', 'both', 'all', 'any', 'some', 'more'])

/** POST /me/picks: the profile's words and picks matched against the fixture events, the
 *  best `count` with a one-sentence reason each, in the backend's shape. 422 with an
 *  empty profile, like the backend; no model, so no daily cache either: the same profile
 *  gives the same picks. */
export async function scoutPicks({ count = 5 } = {}) {
  await sleep()
  const { email } = currentUser()
  if (!Number.isInteger(count) || count < 1 || count > 10) {
    throw new ApiError(422, [{ loc: ['body', 'count'], msg: 'count must be between 1 and 10' }])
  }
  const profile = db.profiles[email] ?? {}
  if (!Object.values(profile).some((v) => (Array.isArray(v) ? v.length > 0 : Boolean(v)))) {
    throw new ApiError(422, 'Scout needs a profile first: answer the questionnaire or fill in /profile')
  }
  const list = currentList()
  const words = [...new Set(
    [profile.about, profile.looking_for, ...(profile.interests ?? [])].join(' ').toLowerCase().match(/[a-z0-9]{3,}/g) ?? [],
  )].filter((w) => !SCOUT_STOP.has(w))
  const picked = {
    categories: new Set(profile.categories ?? []),
    tags: new Set([...(profile.subcategories ?? []), ...(profile.tags ?? [])]),
    sources: new Set(profile.sources ?? []),
  }
  const candidates = allRows()
    .filter((row) => !isHidden(row.id) && duplicateOf(row.id) === null && !list.hidden.includes(row.id)
      && list.rsvps[row.id] !== 'going')
    .map(effective)
  const scored = candidates
    .map((e) => {
      const text = `${e.title} ${e.description ?? ''} ${e.location_name ?? ''} ${e.tags.join(' ')}`.toLowerCase()
      const reasons = []
      let score = 0
      const hits = words.filter((w) => text.includes(w))
      if (hits.length) {
        score += hits.length
        reasons.push(`It mentions ${hits.slice(0, 2).join(' and ')}, which you wrote about`)
      }
      const tags = e.tags.filter((t) => picked.tags.has(t))
      if (tags.length) {
        score += tags.length
        reasons.push(`It is tagged ${tags.map(prettyTag).join(' and ')}, which you asked for`)
      }
      if (e.category && picked.categories.has(e.category)) {
        score += 2
        reasons.push(`A ${e.category} event, one of the kinds you picked`)
      }
      if (picked.sources.has(e.source_id)) {
        score += 1
        reasons.push(`From ${prettySourceId(e.source_id)}, which you picked`)
      }
      return { e, score, reason: reasons.length ? `${reasons[0]}.` : '' }
    })
    .filter(({ score }) => score > 0)
    .sort((a, b) => b.score - a.score || byStartTime(a.e, b.e))
    .slice(0, count)
  return {
    picks: scored.map(({ e, reason }) => ({ event: withStatus(toEventCard(e), list), reason })),
    requested: count,
    candidates: candidates.length,
    generated_at: new Date().toISOString(),
  }
}

// -- feed, list, decisions ------------------------------------------------------

// What the backend would say about each card's placement (EventCard.reasons, strongest
// first), in a fixed rotation so the deck's "why this card?" sheet can be seen offline:
// the user's own saves, people with similar tastes, the crowd, the clock, variety.
const r = (kind, text, detail, weight, extra = {}) => ({ kind, label: text, summary: text, detail, weight, tags: [], count: null, ...extra })
const MOCK_REASONS = [
  [
    r('for-you', 'You like Harvard SEAS events', 'From your hearts and saves, and from the cards you lingered on or passed.', 0.62, { tags: ['source:harvard_seas'] }),
    r('for-you', 'You like arts events', 'From your hearts and saves, and from the cards you lingered on or passed.', 0.31, { tags: ['arts'] }),
    r('soon', 'Starts in 2 days', 'Sooner events rank a little higher; the lift fades over about a week.', 0.15),
    r('held-back', 'You often pass on evening events', 'From the cards like this that you passed on or turned down.', -0.2, { tags: ['evening'] }),
  ],
  [r('people-like-you', 'Saved by 4 people with tastes like yours', 'People whose choices look like yours saved it.', 0.3, { count: 4 })],
  [r('popular', 'Popular here: free food events', 'What students here tend to save, standing in while your own history says little.', 0.25, { tags: ['free-food'] })],
  [],
  [
    r('explore', 'Something different for you',
      'Moved up 6 places for variety. One card in five is something your feed knows less about, so it can notice a new interest.', null),
    r('popular', 'Popular here: wellness events', 'What students here tend to save, standing in while your own history says little.', 0.1, { tags: ['wellness'] }),
  ],
  [r('soon', 'Starts within a day', 'Sooner events rank a little higher; the lift fades over about a week.', 0.18)],
  [],
]

/** GET /feed */
export async function getFeed() {
  await sleep()
  const list = currentList()
  // What the backend's VISIBLE clause drops: hidden events and duplicates (the feed shows
  // the original). Dislikes are per user. Past events stay; see the header.
  const visible = allRows()
    .filter((row) => !isHidden(row.id) && duplicateOf(row.id) === null && !list.hidden.includes(row.id))
    .map(effective)
    .sort(byStartTime)
  return {
    events: visible.map((e, i) => {
      const reasons = MOCK_REASONS[i % MOCK_REASONS.length]
      return withStatus({ ...toEventCard(e), reasons, reason: reasons[0]?.kind ?? null }, list)
    }),
    next_cursor: null,
  }
}

/** GET /me/rsvps */
export async function getMyList() {
  await sleep()
  const list = currentList()
  // A saved event stays on the list if an admin later marks it a duplicate (the user
  // chose that row); a hidden one does not.
  return allRows()
    .filter((row) => list.rsvps[row.id] && !isHidden(row.id))
    .map(effective)
    .sort(byStartTime)
    .map((e) => withStatus(toEventCard(e), list))
}

/** POST /events/{id}/rsvp with body {status: "going" | "interested"} */
export async function setRsvp(id, status = 'going') {
  await sleep()
  const list = currentList()
  rowOr404(id)
  if (status !== 'going' && status !== 'interested') throw new ApiError(422, 'status must be going or interested.')
  list.rsvps[id] = status // one entry per user and event: saving again overwrites it
  persist()
  return null
}

/** DELETE /events/{id}/rsvp */
export async function deleteRsvp(id) {
  await sleep()
  const list = currentList()
  rowOr404(id)
  delete list.rsvps[id] // succeeds whether or not there was one
  persist()
  return null
}

/** POST /events/{id}/interaction with body {action: "like" | "dislike" | "skip"} */
export async function recordInteraction(id, action) {
  await sleep()
  const list = currentList()
  rowOr404(id)
  // The real backend appends a row to `interactions` for the recommender. The mock keeps
  // only what is visible, which follows the latest signal: `liked` while it is a like,
  // hidden while it is a dislike (a later like or skip, Undo, brings the event back).
  // Both are counted per user for the admin's stats.
  if (action === 'like') list.liked[id] = true
  else delete list.liked[id]
  list.hidden = list.hidden.filter((h) => h !== Number(id))
  if (action === 'dislike') list.hidden.push(Number(id))
  persist()
  return null
}

/** POST /signals with body {signals: [...]}. The real backend aggregates these into the
 *  recommender's totals; the mock just keeps the raw rows (capped) so the pipeline can
 *  be inspected in localStorage and asserted in tests. Never throws: best-effort. */
export async function postSignals(signals) {
  const email = getToken() && getEmail()
  if (!email || !Array.isArray(signals)) return null
  const at = new Date().toISOString()
  db.signals.push(...signals.map((s) => ({ ...s, email, at })))
  db.signals = db.signals.slice(-500)
  persist()
  return null
}

// -- admin ----------------------------------------------------------------------

/** GET /admin/events?q&source_id&hidden&max_confidence&include_past&limit&offset */
export async function adminListEvents(params = {}) {
  await sleep()
  requireAdmin()
  const { q, source_id, hidden, max_confidence, include_past, limit = 50, offset = 0 } = params
  const needle = q ? q.toLowerCase() : null
  const flag = (v) => v === true || v === 'true' // the real backend reads these from the query string
  const matching = allRows()
    .map(effective)
    .filter(
      (e) =>
        (needle === null || e.title.toLowerCase().includes(needle) || (e.description ?? '').toLowerCase().includes(needle)) &&
        (!source_id || e.source_id === source_id) &&
        (hidden == null || isHidden(e.id) === flag(hidden)) &&
        (max_confidence == null || (e.confidence !== null && e.confidence <= Number(max_confidence))) &&
        (flag(include_past) || isUpcoming(e)),
    )
    .sort(byStartTime)
  const page = matching.slice(Number(offset), Number(offset) + Number(limit))
  return { events: page.map((e) => toAdminEvent(rowOr404(e.id))), total: matching.length }
}

/** POST /admin/events with a ManualEvent body */
export async function adminCreateEvent(body) {
  await sleep()
  requireAdmin()
  rejectUnknownKeys(body)
  const row = {
    id: MANUAL_ID_BASE + db.admin.manual.length + 1,
    source_id: 'manual',
    external_id: `manual-${Math.random().toString(16).slice(2, 14)}`,
    ...Object.fromEntries(EDITABLE.map((field) => [field, body[field] ?? null])),
    tags: [],
    extracted_at: new Date().toISOString(),
    confidence: 1,
  }
  validateEvent(row) // the same checks ingest makes
  db.admin.manual.push(row)
  persist()
  return toAdminEvent(row)
}

/** GET /admin/events/{id} */
export async function adminGetEvent(id) {
  await sleep()
  requireAdmin()
  return toAdminEvent(rowOr404(id))
}

/** PATCH /admin/events/{id} with body {hidden?, duplicate_of?}; only the keys sent change */
export async function adminModerateEvent(id, body) {
  await sleep()
  requireAdmin()
  const row = rowOr404(id)
  if ('duplicate_of' in body && body.duplicate_of !== null) {
    const other = Number(body.duplicate_of)
    if (other === row.id) throw new ApiError(422, 'An event cannot be a duplicate of itself')
    if (!allRows().some((r) => r.id === other)) throw new ApiError(422, 'duplicate_of names an event that does not exist')
  }
  if (typeof body.hidden === 'boolean') {
    db.admin.hidden = db.admin.hidden.filter((h) => h !== row.id)
    if (body.hidden) db.admin.hidden.push(row.id)
  }
  if ('duplicate_of' in body) {
    if (body.duplicate_of === null) delete db.admin.duplicates[row.id]
    else db.admin.duplicates[row.id] = Number(body.duplicate_of)
  }
  touch(row.id)
  return toAdminEvent(row)
}

/** PUT /admin/events/{id}/overrides: the whole set, replacing the previous one */
export async function adminSetOverrides(id, overrides) {
  await sleep()
  requireAdmin()
  const row = rowOr404(id)
  rejectUnknownKeys(overrides)
  validateEvent({ ...row, ...overrides }) // the event as users would read it
  db.admin.overrides[row.id] = { ...overrides }
  touch(row.id)
  return toAdminEvent(row)
}

/** DELETE /admin/events/{id}/overrides */
export async function adminClearOverrides(id) {
  await sleep()
  requireAdmin()
  const row = rowOr404(id)
  delete db.admin.overrides[row.id]
  touch(row.id)
  return toAdminEvent(row)
}

/** GET /admin/sources */
export async function adminListSources() {
  await sleep()
  requireAdmin()
  const bySource = new Map()
  for (const row of allRows()) {
    const e = effective(row)
    const s = bySource.get(row.source_id) ?? {
      source_id: row.source_id, events: 0, upcoming: 0, hidden: 0, duplicates: 0, edited: 0,
      last_extracted_at: null, confidences: [],
    }
    s.events += 1
    if (isUpcoming(e)) s.upcoming += 1
    if (isHidden(row.id)) s.hidden += 1
    if (duplicateOf(row.id) !== null) s.duplicates += 1
    if (hasOverrides(row.id)) s.edited += 1
    if (!s.last_extracted_at || Date.parse(row.extracted_at) > Date.parse(s.last_extracted_at)) s.last_extracted_at = row.extracted_at
    if (row.confidence !== null) s.confidences.push(row.confidence)
    bySource.set(row.source_id, s)
  }
  return [...bySource.values()]
    .sort((a, b) => a.source_id.localeCompare(b.source_id))
    .map(({ confidences, ...s }) => ({
      ...s,
      avg_confidence: confidences.length ? Math.round((confidences.reduce((sum, c) => sum + c, 0) / confidences.length) * 100) / 100 : null,
    }))
}

/** GET /admin/users */
export async function adminListUsers() {
  await sleep()
  requireAdmin()
  return userRows()
}

/** PATCH /admin/users/{id} with body {role} */
export async function adminSetRole(id, role) {
  await sleep()
  const admin = requireAdmin()
  if (role !== 'user' && role !== 'admin') {
    throw new ApiError(422, [{ loc: ['body', 'role'], msg: "Input should be 'user' or 'admin'" }])
  }
  // The last admin demoting themselves would lock everyone out of /admin.
  if (Number(id) === admin.id && role !== 'admin') throw new ApiError(409, 'You cannot remove your own admin role')
  const user = userRows().find((u) => u.id === Number(id))
  if (!user) throw new ApiError(404, 'No user with this id')
  db.roles[user.email] = role
  persist()
  return { ...user, role }
}

// -- ask ------------------------------------------------------------------------

/** POST /ask. The mock has no model: it scores the visible events by how many words of
 *  the question appear in their text, answers with the best few, and returns them as the
 *  events the answer relied on, which is the shape the backend's RAG route returns. */
export async function ask(question) {
  await sleep()
  const list = currentList()
  const words = [...new Set(String(question ?? '').toLowerCase().match(/[a-z0-9]{3,}/g) ?? [])]
  if (!words.length) throw new ApiError(422, 'question must not be empty.')
  const matches = allRows()
    .filter((row) => !isHidden(row.id) && duplicateOf(row.id) === null && !list.hidden.includes(row.id))
    .map(effective)
    .map((e) => {
      const text = `${e.title} ${e.description ?? ''} ${e.location_name ?? ''} ${e.category ?? ''} ${e.tags.join(' ')}`.toLowerCase()
      return { e, score: words.filter((w) => text.includes(w)).length }
    })
    .filter(({ score }) => score > 0)
    .sort((a, b) => b.score - a.score || byStartTime(a.e, b.e))
    .slice(0, 3)
  const events = matches.map(({ e }) => withStatus(toEventCard(e), list))
  const named = events.map((e) => `${e.title} (${new Date(e.start_time).toLocaleDateString()})`).join('; ')
  const answer = events.length
    ? `Mock answer: ${events.length === 1 ? 'one event matches' : `${events.length} events match`} your question. ${named}.`
    : 'Mock answer: none of the fixture events match those words.'
  return { answer, events }
}
