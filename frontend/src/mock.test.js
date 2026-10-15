// The mock backend's behaviour, which is also what frontend/BACKEND_NEEDS.md asks the
// real backend to do. Each test signs in through the same auth.js the app uses.
import { beforeEach, describe, expect, it, vi } from 'vitest'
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

async function signUp(email, password = 'password123') {
  const { token } = await mock.register(email, password)
  saveSession({ token, email })
}

describe('accounts', () => {
  it('registers each email once', async () => {
    await expect(mock.register('a@college.edu', 'password123')).resolves.toHaveProperty('token')
    await expect(mock.register('a@college.edu', 'password123')).rejects.toMatchObject({ status: 409 })
  })

  it('rejects short passwords and malformed emails', async () => {
    await expect(mock.register('a@college.edu', 'short')).rejects.toMatchObject({ status: 422 })
    await expect(mock.register('not-an-email', 'password123')).rejects.toMatchObject({ status: 422 })
  })

  it('logs in only with the registered password', async () => {
    await mock.register('a@college.edu', 'password123')
    await expect(mock.login('a@college.edu', 'wrongpass1')).rejects.toMatchObject({ status: 401 })
    await expect(mock.login('nobody@college.edu', 'password123')).rejects.toMatchObject({ status: 401 })
    await expect(mock.login('a@college.edu', 'password123')).resolves.toHaveProperty('token')
  })

  it('treats emails case-insensitively, like the backend', async () => {
    await mock.register('Austin@College.edu', 'password123')
    await expect(mock.register('austin@college.edu', 'password123')).rejects.toMatchObject({ status: 409 })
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
