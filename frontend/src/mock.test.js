// The mock backend's behaviour, which is also what frontend/BACKEND_NEEDS.md asks the
// real backend to do. Each test signs in through the same auth.js the app uses.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearSession, saveSession } from './auth.js'

// The required EventCard fields in contracts/openapi.yaml.
const EVENT_CARD_FIELDS = [
  'id', 'title', 'description', 'category', 'start_time', 'end_time',
  'location_name', 'image_url', 'source_id', 'rsvp_url', 'rsvp_status',
]

let mock

beforeEach(async () => {
  localStorage.clear()
  vi.resetModules() // the mock reads localStorage once, when it is imported
  mock = await import('./mock.js')
})

// A username derived from the email, so every sign-up in these tests gets a distinct,
// valid handle without each call having to invent one. 'user' is appended so a one-letter
// local part clears the 3-character floor and 'admin@...' does not land on a reserved name.
const handleFor = (email) =>
  `${email.toLowerCase().split('@')[0].replace(/[^a-z0-9_]/g, '')}user`.slice(0, 20)

async function signUp(email, password = 'password123') {
  const { token } = await mock.register(email, handleFor(email), password)
  saveSession({ token, email })
}

describe('accounts', () => {
  it('registers each email once', async () => {
    await expect(mock.register('a@college.edu', 'ada', 'password123')).resolves.toHaveProperty('token')
    await expect(mock.register('a@college.edu', 'adb', 'password123')).rejects.toMatchObject({ status: 409 })
  })

  it('registers each username once', async () => {
    await expect(mock.register('a@college.edu', 'ada', 'password123')).resolves.toHaveProperty('token')
    await expect(mock.register('b@college.edu', 'ADA', 'password123')).rejects.toMatchObject({ status: 409 })
  })

  it('rejects short passwords, malformed emails and malformed usernames', async () => {
    await expect(mock.register('a@college.edu', 'ada', 'short')).rejects.toMatchObject({ status: 422 })
    await expect(mock.register('not-an-email', 'ada', 'password123')).rejects.toMatchObject({ status: 422 })
    await expect(mock.register('a@college.edu', 'ab', 'password123')).rejects.toMatchObject({ status: 422 })
    await expect(mock.register('a@college.edu', 'has space', 'password123')).rejects.toMatchObject({ status: 422 })
    await expect(mock.register('a@college.edu', 'admin', 'password123')).rejects.toMatchObject({ status: 422 })
  })

  it('logs in only with the registered password', async () => {
    await mock.register('a@college.edu', 'ada', 'password123')
    await expect(mock.login('a@college.edu', 'wrongpass1')).rejects.toMatchObject({ status: 401 })
    await expect(mock.login('nobody@college.edu', 'password123')).rejects.toMatchObject({ status: 401 })
    await expect(mock.login('a@college.edu', 'password123')).resolves.toHaveProperty('token')
  })

  it('treats emails case-insensitively, like the backend', async () => {
    await mock.register('Austin@College.edu', 'austin', 'password123')
    await expect(mock.register('austin@college.edu', 'austin2', 'password123')).rejects.toMatchObject({ status: 409 })
    await expect(mock.login('AUSTIN@college.edu', 'password123')).resolves.toHaveProperty('token')
  })

  it('refuses list calls when signed out', async () => {
    clearSession()
    await expect(mock.getFeed()).rejects.toMatchObject({ status: 401 })
    await expect(mock.getMyList()).rejects.toMatchObject({ status: 401 })
  })
})

describe('feed and My list', () => {
  beforeEach(() => signUp('a@college.edu'))

  it('returns EventCards with every field the contract requires', async () => {
    const { events, next_cursor } = await mock.getFeed()
    expect(events).toHaveLength(25)
    expect(next_cursor).toBeNull()
    for (const card of events) for (const field of EVENT_CARD_FIELDS) expect(card).toHaveProperty(field)
  })

  it("puts I'm Going and Maybe I'll Go on My list with their status", async () => {
    await mock.setRsvp(1, 'going')
    await mock.setRsvp(2, 'interested')
    const mine = await mock.getMyList()
    expect(mine.map((e) => [e.id, e.rsvp_status])).toEqual([[1, 'going'], [2, 'interested']])
    const { events } = await mock.getFeed()
    expect(events.find((e) => e.id === 1).rsvp_status).toBe('going')
  })

  it('keeps one entry per event: saving again changes the status', async () => {
    await mock.setRsvp(1, 'interested')
    await mock.setRsvp(1, 'going')
    expect((await mock.getMyList()).map((e) => [e.id, e.rsvp_status])).toEqual([[1, 'going']])
  })

  it('Remove takes the event off My list but leaves it in the feed', async () => {
    await mock.setRsvp(1, 'going')
    await mock.deleteRsvp(1)
    expect(await mock.getMyList()).toEqual([])
    const { events } = await mock.getFeed()
    expect(events.find((e) => e.id === 1).rsvp_status).toBe('none')
  })

  it('a like or skip after a dislike brings the event back (Undo)', async () => {
    await mock.recordInteraction(1, 'dislike')
    await mock.recordInteraction(1, 'skip')
    expect((await mock.getFeed()).events.some((e) => e.id === 1)).toBe(true)
  })

  it('a dislike removes the event from the feed', async () => {
    await mock.recordInteraction(1, 'dislike')
    const { events } = await mock.getFeed()
    expect(events.some((e) => e.id === 1)).toBe(false)
    expect(events).toHaveLength(24)
  })

  it("a like marks I'm interested and a skip takes it back, hiding nothing", async () => {
    const liked = async () => (await mock.getFeed()).events.find((e) => e.id === 1).liked
    expect(await liked()).toBe(false)
    await mock.recordInteraction(1, 'like')
    expect(await liked()).toBe(true)
    await mock.recordInteraction(1, 'skip')
    expect(await liked()).toBe(false)
    expect((await mock.getFeed()).events).toHaveLength(25)
  })

  it('answers 404 for an unknown event', async () => {
    await expect(mock.setRsvp(999, 'going')).rejects.toMatchObject({ status: 404 })
    await expect(mock.recordInteraction(999, 'like')).rejects.toMatchObject({ status: 404 })
  })

  it("keeps each user's list separate", async () => {
    await mock.setRsvp(1, 'going')
    await signUp('b@college.edu')
    expect(await mock.getMyList()).toEqual([])
  })

  it('remembers lists across a reload', async () => {
    await mock.setRsvp(1, 'going')
    vi.resetModules()
    const reloaded = await import('./mock.js')
    expect((await reloaded.getMyList()).map((e) => e.id)).toEqual([1])
  })
})

// -- admin ----------------------------------------------------------------------

// The required AdminEvent fields in contracts/openapi.yaml.
const ADMIN_EVENT_FIELDS = [
  'id', 'source_id', 'external_id', 'source_url', 'title', 'description', 'category', 'start_time', 'end_time',
  'location_name', 'location_address', 'location_lat', 'location_lng', 'image_url', 'rsvp_url', 'tags',
  'extracted_at', 'confidence', 'hidden', 'duplicate_of', 'overrides', 'scraped', 'admin_updated_at', 'stats',
]

const MANUAL = { title: 'Hand-typed', start_time: '2026-12-01T18:00:00Z', source_url: 'https://example.edu/e' }

// Every admin call, as thunks so each test can start them one at a time.
const adminCalls = (m) => [
  () => m.adminListEvents(),
  () => m.adminGetEvent(1),
  () => m.adminCreateEvent(MANUAL),
  () => m.adminModerateEvent(1, { hidden: true }),
  () => m.adminSetOverrides(1, {}),
  () => m.adminClearOverrides(1),
  () => m.adminListSources(),
  () => m.adminListUsers(),
  () => m.adminSetRole(1, 'admin'),
]

describe('roles', () => {
  it('gives an account whose email starts with admin the admin role, everyone else user', async () => {
    await signUp('admin@college.edu')
    expect(await mock.getMe()).toEqual({ id: 1, email: 'admin@college.edu', username: 'adminuser', role: 'admin', onboarded: false })
    await signUp('a@college.edu')
    expect(await mock.getMe()).toEqual({ id: 2, email: 'a@college.edu', username: 'auser', role: 'user', onboarded: false })
  })

  it('answers 403, not 401, to a signed-in user on every admin call', async () => {
    await signUp('a@college.edu')
    for (const call of adminCalls(mock)) await expect(call()).rejects.toMatchObject({ status: 403 })
  })

  it('answers 401 when signed out', async () => {
    clearSession()
    await expect(mock.getMe()).rejects.toMatchObject({ status: 401 })
    await expect(mock.adminListEvents()).rejects.toMatchObject({ status: 401 })
  })
})

describe('admin events', () => {
  const NOW = new Date('2026-10-20T12:00:00Z') // 7 fixture events are over by then, 18 are not

  beforeEach(async () => {
    vi.useFakeTimers({ toFake: ['Date'] }) // only Date: the mock's setTimeout must still fire
    vi.setSystemTime(NOW)
    await signUp('admin@college.edu')
  })
  afterEach(() => vi.useRealTimers())

  it('lists upcoming events by default, soonest first, and every event with include_past', async () => {
    const page = await mock.adminListEvents()
    expect(page.total).toBe(18)
    expect(page.events.map((e) => e.id).slice(0, 3)).toEqual([19, 3, 14])
    for (const field of ADMIN_EVENT_FIELDS) expect(page.events[0]).toHaveProperty(field)
    expect((await mock.adminListEvents({ include_past: true })).total).toBe(25)
  })

  it('filters by text, source, visibility and confidence', async () => {
    const all = { include_past: true }
    expect((await mock.adminListEvents({ ...all, q: 'RESUME' })).events.map((e) => e.id)).toEqual([1, 2])
    expect((await mock.adminListEvents({ ...all, source_id: 'student_union' })).total).toBe(9)
    expect((await mock.adminListEvents({ ...all, max_confidence: 0.8 })).events.map((e) => e.id)).toEqual([24])
    await mock.adminModerateEvent(3, { hidden: true })
    expect((await mock.adminListEvents({ ...all, hidden: true })).events.map((e) => e.id)).toEqual([3])
    expect((await mock.adminListEvents({ ...all, hidden: false })).total).toBe(24)
  })

  it('pages with limit and offset and reports the total', async () => {
    const first = await mock.adminListEvents({ include_past: true, limit: 10, offset: 0 })
    const third = await mock.adminListEvents({ include_past: true, limit: 10, offset: 20 })
    expect(first.events).toHaveLength(10)
    expect(third.events).toHaveLength(5)
    expect(third.total).toBe(25)
    expect(first.events.map((e) => e.id)).not.toContain(third.events[0].id)
  })

  it('overrides change what users see, show the scraped value, and DELETE restores it', async () => {
    const before = await mock.adminGetEvent(1)
    expect(before.overrides).toEqual({})
    const after = await mock.adminSetOverrides(1, { title: 'Renamed', end_time: null })
    expect(after).toMatchObject({ title: 'Renamed', end_time: null, scraped: { title: before.title, end_time: before.end_time } })
    expect(after.admin_updated_at).not.toBeNull()
    expect((await mock.getFeed()).events.find((e) => e.id === 1)).toMatchObject({ title: 'Renamed', end_time: null })
    const restored = await mock.adminClearOverrides(1)
    expect(restored).toMatchObject({ title: before.title, end_time: before.end_time, overrides: {}, scraped: {} })
  })

  it('PUT replaces the whole set', async () => {
    await mock.adminSetOverrides(1, { title: 'One' })
    const after = await mock.adminSetOverrides(1, { location_name: 'Elsewhere' })
    expect(after.overrides).toEqual({ location_name: 'Elsewhere' })
    expect(after.title).not.toBe('One')
  })

  it('rejects overrides that break the event schema, and stores nothing', async () => {
    await expect(mock.adminSetOverrides(1, { title: '' })).rejects.toMatchObject({ status: 422 })
    await expect(mock.adminSetOverrides(1, { location_lat: 123 })).rejects.toMatchObject({ status: 422 })
    await expect(mock.adminSetOverrides(1, { bogus: 1 })).rejects.toMatchObject({ status: 422 })
    expect((await mock.adminGetEvent(1)).overrides).toEqual({})
  })

  it('hidden events leave the feed and My list; duplicates leave the feed but stay on My list', async () => {
    await mock.setRsvp(3, 'going')
    await mock.setRsvp(4, 'interested')
    await mock.adminModerateEvent(3, { hidden: true })
    await mock.adminModerateEvent(4, { duplicate_of: 5 })
    const ids = (await mock.getFeed()).events.map((e) => e.id)
    expect(ids).not.toContain(3)
    expect(ids).not.toContain(4)
    expect((await mock.getMyList()).map((e) => e.id)).toEqual([4])
    await mock.adminModerateEvent(3, { hidden: false })
    await mock.adminModerateEvent(4, { duplicate_of: null })
    const back = (await mock.getFeed()).events.map((e) => e.id)
    expect(back).toContain(3)
    expect(back).toContain(4)
  })

  it('duplicate_of must name another existing event', async () => {
    await expect(mock.adminModerateEvent(1, { duplicate_of: 1 })).rejects.toMatchObject({ status: 422 })
    await expect(mock.adminModerateEvent(1, { duplicate_of: 999 })).rejects.toMatchObject({ status: 422 })
    await expect(mock.adminModerateEvent(999, { hidden: true })).rejects.toMatchObject({ status: 404 })
  })

  it('counts likes, dislikes and RSVPs across users', async () => {
    await mock.setRsvp(5, 'going')
    await mock.recordInteraction(5, 'like')
    await signUp('b@college.edu')
    await mock.recordInteraction(5, 'dislike')
    await signUp('admin2@college.edu')
    expect((await mock.adminGetEvent(5)).stats).toEqual({ likes: 1, dislikes: 1, rsvps: 1 })
  })

  it('creates a manual event under source manual and shows it to users', async () => {
    const created = await mock.adminCreateEvent(MANUAL)
    expect(created).toMatchObject({ source_id: 'manual', title: 'Hand-typed', confidence: 1, tags: [], hidden: false })
    expect(created.external_id).toMatch(/^manual-/)
    expect((await mock.adminGetEvent(created.id)).id).toBe(created.id)
    expect((await mock.getFeed()).events.some((e) => e.id === created.id)).toBe(true)
  })

  it('validates a manual event like ingest', async () => {
    await expect(mock.adminCreateEvent({ title: 'No url', start_time: MANUAL.start_time })).rejects.toMatchObject({ status: 422 })
    await expect(mock.adminCreateEvent({ ...MANUAL, category: 'party' })).rejects.toMatchObject({ status: 422 })
    await expect(mock.adminCreateEvent({ ...MANUAL, source_id: 'x' })).rejects.toMatchObject({ status: 422 })
  })

  it('counts per source', async () => {
    await mock.adminModerateEvent(1, { hidden: true })
    await mock.adminSetOverrides(2, { title: 'Edited' })
    const rows = await mock.adminListSources()
    expect(rows.map((r) => r.source_id)).toEqual(['career_center', 'cs_department', 'student_union'])
    expect(rows[0]).toMatchObject({ events: 8, hidden: 1, edited: 1, duplicates: 0 })
    expect(rows[0].avg_confidence).toBeGreaterThan(0)
    expect(rows[0].last_extracted_at).toBeTruthy()
  })

  it('keeps admin changes across a reload', async () => {
    await mock.adminSetOverrides(1, { title: 'Kept' })
    await mock.adminModerateEvent(2, { hidden: true })
    vi.resetModules()
    const reloaded = await import('./mock.js')
    expect((await reloaded.adminGetEvent(1)).title).toBe('Kept')
    expect((await reloaded.adminGetEvent(2)).hidden).toBe(true)
  })
})

describe('admin users', () => {
  beforeEach(async () => {
    await signUp('a@college.edu')
    await signUp('admin@college.edu')
  })

  it('lists every account oldest first', async () => {
    expect(await mock.adminListUsers()).toEqual([
      { id: 1, email: 'a@college.edu', username: 'auser', role: 'user', onboarded: false },
      { id: 2, email: 'admin@college.edu', username: 'adminuser', role: 'admin', onboarded: false },
    ])
  })

  it('changes a role, which takes effect at once', async () => {
    expect(await mock.adminSetRole(1, 'admin')).toEqual({ id: 1, email: 'a@college.edu', username: 'auser', role: 'admin', onboarded: false })
    saveSession({ token: 'mock-token-for-a@college.edu', email: 'a@college.edu' })
    expect((await mock.getMe()).role).toBe('admin')
    await expect(mock.adminListUsers()).resolves.toHaveLength(2)
  })

  it('refuses an admin removing their own admin role with 409', async () => {
    await expect(mock.adminSetRole(2, 'user')).rejects.toMatchObject({ status: 409 })
    expect((await mock.getMe()).role).toBe('admin')
  })

  it('answers 404 for an unknown user and 422 for an unknown role', async () => {
    await expect(mock.adminSetRole(99, 'admin')).rejects.toMatchObject({ status: 404 })
    await expect(mock.adminSetRole(1, 'owner')).rejects.toMatchObject({ status: 422 })
  })
})

describe('ask', () => {
  beforeEach(() => signUp('a@college.edu'))

  it('answers from the fixture events that share words with the question', async () => {
    const { answer, events } = await mock.ask('career fair')
    expect(typeof answer).toBe('string')
    expect(events.length).toBeGreaterThan(0)
    for (const field of EVENT_CARD_FIELDS) expect(events[0]).toHaveProperty(field)
    expect(events[0].title.toLowerCase()).toContain('career')
  })

  it('returns no events when nothing matches', async () => {
    const { events } = await mock.ask('zzzz qqqq')
    expect(events).toEqual([])
  })

  it('refuses an empty question and a signed-out caller', async () => {
    await expect(mock.ask('   ')).rejects.toMatchObject({ status: 422 })
    clearSession()
    await expect(mock.ask('anything')).rejects.toMatchObject({ status: 401 })
  })
})

describe('profile and onboarding', () => {
  beforeEach(() => signUp('a@college.edu'))

  it('starts not onboarded, with an empty profile', async () => {
    expect((await mock.getMe()).onboarded).toBe(false)
    expect(await mock.getMyProfile()).toEqual({})
  })

  it('saves the whole profile and marks the account onboarded, even for {}', async () => {
    const profile = {
      categories: ['arts'], subcategories: ['film-screening'], tags: ['free'], sources: ['harvard_gazette'],
      about: 'Junior.', interests: ['jazz'],
    }
    expect(await mock.putMyProfile(profile)).toEqual(profile)
    expect(await mock.getMyProfile()).toEqual(profile)
    expect((await mock.getMe()).onboarded).toBe(true)
    // PUT replaces: {} clears the profile but the account stays onboarded.
    expect(await mock.putMyProfile({})).toEqual({})
    expect(await mock.getMyProfile()).toEqual({})
    expect((await mock.getMe()).onboarded).toBe(true)
  })

  it('answers 422 to a slug the taxonomy lacks, an unknown key or an overfull field, and stores nothing', async () => {
    await expect(mock.putMyProfile({ tags: ['free-food'] })).rejects.toMatchObject({ status: 422 }) // the extractor's word, not the taxonomy's
    await expect(mock.putMyProfile({ categories: ['film-screening'] })).rejects.toMatchObject({ status: 422 }) // a subcategory, wrong kind
    await expect(mock.putMyProfile({ nickname: 'x' })).rejects.toMatchObject({ status: 422 })
    await expect(mock.putMyProfile({ interests: Array.from({ length: 11 }, (_, i) => `i${i}`) })).rejects.toMatchObject({ status: 422 })
    await expect(mock.putMyProfile({ about: 'x'.repeat(301) })).rejects.toMatchObject({ status: 422 })
    await expect(mock.putMyProfile({ sources: ['a', 'a'] })).rejects.toMatchObject({ status: 422 })
    expect((await mock.getMe()).onboarded).toBe(false)
    expect(await mock.getMyProfile()).toEqual({})
  })

  it('keeps an unknown source, since targets come and go', async () => {
    await expect(mock.putMyProfile({ sources: ['harvard_hsph'] })).resolves.toEqual({ sources: ['harvard_hsph'] })
  })

  it('keeps each account apart and needs a session', async () => {
    await mock.putMyProfile({ categories: ['arts'] })
    await signUp('b@college.edu')
    expect(await mock.getMyProfile()).toEqual({})
    expect((await mock.getMe()).onboarded).toBe(false)
    clearSession()
    await expect(mock.getMyProfile()).rejects.toMatchObject({ status: 401 })
    await expect(mock.putMyProfile({})).rejects.toMatchObject({ status: 401 })
  })
})

describe('Scout picks (POST /me/picks)', () => {
  beforeEach(() => signUp('a@college.edu'))

  it('needs a profile and a count from 1 to 10', async () => {
    await expect(mock.scoutPicks()).rejects.toMatchObject({ status: 422 })
    await mock.putMyProfile({ interests: ['music'] })
    await expect(mock.scoutPicks({ count: 0 })).rejects.toMatchObject({ status: 422 })
    await expect(mock.scoutPicks({ count: 11 })).rejects.toMatchObject({ status: 422 })
    clearSession()
    await expect(mock.scoutPicks()).rejects.toMatchObject({ status: 401 })
  })

  it('picks the fixture events that match the profile, with a reason each, in the contract shape', async () => {
    await mock.putMyProfile({ interests: ['music'], categories: ['social'] })
    const body = await mock.scoutPicks({ count: 5 })
    expect(body).toMatchObject({ requested: 5 })
    expect(body.candidates).toBeGreaterThan(0)
    expect(new Date(body.generated_at).toString()).not.toBe('Invalid Date')
    expect(body.picks.length).toBeGreaterThan(0)
    expect(body.picks.length).toBeLessThanOrEqual(5)
    for (const pick of body.picks) {
      expect(pick.event).toHaveProperty('id')
      expect(pick.event).toHaveProperty('rsvp_status')
      expect(pick.reason).toMatch(/\.$/)
      const text = `${pick.event.title} ${pick.event.description ?? ''} ${pick.event.tags.join(' ')} ${pick.event.category}`.toLowerCase()
      expect(text.includes('music') || pick.event.category === 'social').toBe(true)
    }
    // The best first: a music event that is also social outranks a social one that is not.
    const first = body.picks[0]
    expect(`${first.event.title} ${first.event.description ?? ''} ${first.event.tags.join(' ')}`.toLowerCase()).toContain('music')
    expect((await mock.scoutPicks({ count: 1 })).picks).toHaveLength(1)
  })

  it('leaves out what the user turned down or is already going to', async () => {
    await mock.putMyProfile({ categories: ['social'] })
    const [first, second] = (await mock.scoutPicks({ count: 5 })).picks.map((p) => p.event.id)
    await mock.setRsvp(first, 'going')
    await mock.recordInteraction(second, 'dislike')
    const ids = (await mock.scoutPicks({ count: 5 })).picks.map((p) => p.event.id)
    expect(ids).not.toContain(first)
    expect(ids).not.toContain(second)
  })
})
