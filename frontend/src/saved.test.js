// Saved: the user's own plans (saved.js) and the page (pages/Saved.jsx) against a
// stand-in API: the filter and its counts, rows that keep their place until the list
// settles, "Next up", the changes a row makes through decisions.js, the event bus, the
// empty, loading and failed states, and the old addresses that now lead here (App.jsx).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import { startOfDay } from './format.js'
import {
  SAVED_FILTERS,
  applySavedChange,
  changeSaved,
  countSaved,
  filterSaved,
  isSaved,
  liveCue,
  makeSaved,
  nextUp,
  refreshSaved,
  removeSaved,
  restoreSaved,
  savedError,
  savedFilter,
  savedKind,
  settleSaved,
} from './saved.js'

const api = vi.hoisted(() => ({
  getMe: vi.fn(),
  getMyPlans: vi.fn(),
  getFriendsPlans: vi.fn(),
  getFriends: vi.fn(),
  getFriendRequests: vi.fn(),
  setRsvp: vi.fn(),
  deleteRsvp: vi.fn(),
  recordInteraction: vi.fn(),
  postSignals: vi.fn(),
}))
vi.mock('./api.js', () => ({ default: api, USE_MOCK: false, ApiError: class extends Error {} }))
// The event panel (and the map inside it) is EventPanel.jsx's to test; here it only has
// to be there.
vi.mock('./components/EventPanel.jsx', () => ({
  default: () => null,
  useOpenEvent: () => ({ isOpen: false, id: null, event: null, close() {} }),
  decisionError: () => "Couldn't save that. Try again.",
}))
// The shell's daily picks are Chat's; the redirect tests only need the page behind them.
vi.mock('./components/DailyPicks.jsx', () => ({ DailyPicksGate: () => null }))

// Events relative to now, so they are always upcoming: `days` from today at `hour`.
function at(days, hour = 18) {
  const d = startOfDay(new Date())
  d.setDate(d.getDate() + days)
  d.setHours(hour)
  return d
}
function card(id, { days = 1, hour = 18, title = `Event ${id}`, rsvp = 'none', liked = false, friends = [], rsvpUrl = null } = {}) {
  const start = at(days, hour)
  return {
    id,
    title,
    description: '',
    start_time: start.toISOString(),
    end_time: new Date(start.getTime() + 2 * 3600_000).toISOString(),
    location_name: 'Science Center',
    location_address: null,
    source_id: 'harvard_seas',
    category: 'academic',
    tags: [],
    rsvp_url: rsvpUrl,
    going_count: friends.length,
    friends_going: friends.map((username, i) => ({ id: 100 + i, username })),
    rsvp_status: rsvp,
    liked,
  }
}

const going = card(1, { days: 2, rsvp: 'going', liked: true, friends: ['maya'] })
const maybe = card(2, { days: 1, rsvp: 'interested', liked: true })
const hearted = card(3, { days: 3, liked: true })

describe('saved helpers', () => {
  it('reads the filter from ?show= and names each kind of saved', () => {
    expect(SAVED_FILTERS.map((f) => f.label)).toEqual(['All', 'Going', 'Maybe', 'Interested'])
    expect(savedFilter('maybe')).toBe('maybe')
    expect(savedFilter('mine')).toBe('all')
    expect(savedFilter(null)).toBe('all')
    expect([going, maybe, hearted].map(savedKind)).toEqual(['going', 'maybe', 'interested'])
    expect(savedKind({ rsvp_status: 'none', liked: false })).toBeNull()
    expect(isSaved({ ...going, dismissed: { rsvp_status: 'going', liked: true } })).toBe(false)
  })

  it('counts and filters, soonest first', () => {
    const saved = makeSaved([going, maybe, hearted])
    expect(saved.events.map((e) => e.id)).toEqual([2, 1, 3])
    expect(countSaved(saved)).toEqual({ all: 3, going: 1, maybe: 1, interested: 1 })
    expect(filterSaved(saved, 'all').map((e) => e.id)).toEqual([2, 1, 3])
    expect(filterSaved(saved, 'going').map((e) => e.id)).toEqual([1])
    expect(filterSaved(saved, 'interested').map((e) => e.id)).toEqual([3])
  })

  it('keeps a changed or removed row in place until the list settles', () => {
    let saved = makeSaved([going, maybe, hearted])
    // Going -> Maybe on event 1, and event 3 removed.
    saved = applySavedChange(saved, { ...going, rsvp_status: 'interested' })
    saved = applySavedChange(saved, { ...hearted, liked: false })
    expect(countSaved(saved)).toEqual({ all: 2, going: 0, maybe: 2, interested: 0 })
    expect(filterSaved(saved, 'going').map((e) => e.id)).toEqual([1]) // still where it was
    expect(filterSaved(saved, 'maybe').map((e) => e.id)).toEqual([2, 1])
    expect(filterSaved(saved, 'all').map((e) => e.id)).toEqual([2, 1, 3]) // removed, with Undo
    const settled = settleSaved(saved)
    expect(settled.events.map((e) => e.id)).toEqual([2, 1])
    expect(filterSaved(settled, 'going')).toEqual([])
    expect(settleSaved(settled)).toBe(settled)
  })

  it('adds an event saved elsewhere, and leaves a list alone for news about others', () => {
    const saved = makeSaved([going])
    const added = applySavedChange(saved, maybe)
    expect(added.events.map((e) => e.id)).toEqual([2, 1])
    expect(added.base.get(2)).toEqual({ rsvp_status: 'interested', liked: true })
    expect(applySavedChange(saved, card(9))).toBe(saved) // not saved: nothing to add
    expect(applySavedChange(saved, { id: 1, removed: true }).events).toEqual([])
  })

  it('keeps a row taken out while a refresh was in flight, and each row’s base', () => {
    let saved = makeSaved([going, hearted])
    saved = applySavedChange(saved, { ...hearted, liked: false })
    const fresh = refreshSaved(saved, [{ ...going, title: 'Renamed' }, maybe])
    expect(fresh.events.map((e) => e.id)).toEqual([2, 1, 3])
    expect(fresh.events.find((e) => e.id === 1).title).toBe('Renamed')
    expect(fresh.base.get(3)).toEqual({ rsvp_status: 'none', liked: true })
    expect(refreshSaved(null, [going]).events).toEqual([going])
  })

  it('picks the soonest Going event that has not passed as Next up', () => {
    const now = at(0, 12)
    const later = card(5, { days: 4, rsvp: 'going' })
    expect(nextUp([later, going, maybe], now).id).toBe(1)
    expect(nextUp([maybe, hearted], now)).toBeNull()
    // Under way counts; over does not; a multi-day event already running does not.
    const live = { ...card(6, { rsvp: 'going' }), start_time: at(0, 11).toISOString(), end_time: at(0, 13).toISOString() }
    const over = { ...card(7, { rsvp: 'going' }), start_time: at(0, 9).toISOString(), end_time: at(0, 10).toISOString() }
    const running = { ...card(8, { rsvp: 'going' }), start_time: at(-2, 0).toISOString(), end_time: at(4, 0).toISOString() }
    expect(nextUp([over, running, live, going], now).id).toBe(6)
    expect(nextUp([over, running], now)).toBeNull()
    expect(liveCue(live, now)).toMatch(/^Started 1h ago · until /)
    expect(liveCue(running, now)).toBeNull()
    expect(liveCue(going, now)).toBeNull()
  })

  it('never shows a raw error', () => {
    expect(savedError({ status: 0, message: "Couldn't reach Yardbird. Check your connection and try again." })).toMatch(/^Couldn't reach/)
    expect(savedError({ status: 404, message: 'Not Found' })).toBe('Something went wrong. Try again in a moment.')
  })
})

describe('changing a saved event', () => {
  beforeEach(() => {
    api.setRsvp.mockResolvedValue(null)
    api.deleteRsvp.mockResolvedValue(null)
    api.recordInteraction.mockResolvedValue(null)
    vi.spyOn(window, 'open').mockImplementation(() => null)
  })
  afterEach(() => vi.restoreAllMocks())

  it('removes an RSVP and the heart, telling the recommender nothing against it', async () => {
    const next = await removeSaved(going)
    expect(api.deleteRsvp).toHaveBeenCalledWith(1)
    expect(api.recordInteraction).toHaveBeenCalledWith(1, 'skip')
    expect(api.recordInteraction).not.toHaveBeenCalledWith(1, 'dislike')
    expect(next).toMatchObject({ rsvp_status: 'none', liked: false })
  })

  it('moves between Going, Maybe and the heart alone', async () => {
    expect(await changeSaved(going, 'interested')).toMatchObject({ rsvp_status: 'none', liked: true })
    expect(api.deleteRsvp).toHaveBeenCalledWith(1)
    expect(await changeSaved(hearted, 'maybe')).toMatchObject({ rsvp_status: 'interested', liked: true })
    expect(api.setRsvp).toHaveBeenCalledWith(3, 'interested')
    const plain = { ...maybe, liked: false }
    expect(await changeSaved(plain, 'interested')).toMatchObject({ rsvp_status: 'none', liked: true })
    expect(api.recordInteraction).toHaveBeenCalledWith(2, 'like')
  })

  it('puts a removed row back without reopening its sign-up page', async () => {
    const withLink = { ...going, rsvp_url: 'https://example.edu/rsvp' }
    const removed = { ...withLink, rsvp_status: 'none', liked: false }
    const back = await restoreSaved(removed, { rsvp_status: 'going', liked: true })
    expect(api.setRsvp).toHaveBeenCalledWith(1, 'going')
    expect(window.open).not.toHaveBeenCalled()
    expect(back).toMatchObject({ rsvp_status: 'going', liked: true, rsvp_url: 'https://example.edu/rsvp' })
    // Changing to Going from the menu is I'll go, sign-up page and all.
    await changeSaved({ ...withLink, rsvp_status: 'interested' }, 'going')
    expect(window.open).toHaveBeenCalledWith('https://example.edu/rsvp', '_blank', 'noopener')
    // Not for me (from the panel) is undone the usual way.
    const dismissed = { ...hearted, liked: false, dismissed: { rsvp_status: 'none', liked: true } }
    expect(await restoreSaved(dismissed, { rsvp_status: 'none', liked: true })).toMatchObject({ liked: true, dismissed: null })
  })
})

// --- The page ------------------------------------------------------------------------

globalThis.IS_REACT_ACT_ENVIRONMENT = true
const views = []
const wait = (ms = 0) => act(() => new Promise((resolve) => setTimeout(resolve, ms)))
const text = (el) => el.textContent.replace(/\s+/g, ' ').trim()
const button = (container, name) =>
  [...container.querySelectorAll('button')].find((b) => text(b) === name || b.getAttribute('aria-label') === name)
const titles = (container) => [...container.querySelectorAll('.saved-row-link')].map((a) => a.textContent)

async function mount(router) {
  const { AuthProvider } = await import('./AuthContext.jsx')
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container)
  await act(async () => root.render(h(AuthProvider, null, h(RouterProvider, { router }))))
  await wait(10)
  views.push({ root, container })
  return container
}

async function renderSaved(path = '/saved') {
  const { default: Saved } = await import('./pages/Saved.jsx')
  const router = createMemoryRouter([{ path: '/saved', element: h(Saved) }, { path: '/', element: h('p', null, 'Discover') }], {
    initialEntries: [path],
  })
  return { container: await mount(router), router }
}

describe('Saved page', () => {
  beforeEach(() => {
    localStorage.setItem('yardbird.token', `token-${Math.random()}`) // a fresh remembered slot per test
    localStorage.setItem('yardbird.email', 'russ@college.edu')
    localStorage.setItem('yardbird.username', 'russ')
    localStorage.setItem('yardbird.onboarded', 'true')
    api.getMe.mockResolvedValue({ id: 1, email: 'russ@college.edu', username: 'russ', role: 'user', onboarded: true, incoming_requests: 0 })
    api.getMyPlans.mockResolvedValue({ events: [going, maybe, hearted] })
    api.setRsvp.mockResolvedValue(null)
    api.deleteRsvp.mockResolvedValue(null)
    api.recordInteraction.mockResolvedValue(null)
  })

  afterEach(async () => {
    while (views.length) {
      const { root, container } = views.pop()
      await act(async () => root.unmount())
      container.remove()
    }
    document.body.innerHTML = ''
    localStorage.clear()
    vi.clearAllMocks()
  })

  it('shows the saved events by day, with counts, Next up, and each one’s state', async () => {
    const { container } = await renderSaved()
    expect(text(container.querySelector('h1'))).toBe('Saved')
    expect(titles(container)).toEqual(['Event 2', 'Event 1', 'Event 3'])
    const pills = [...container.querySelectorAll('.saved-row .saved-state')].map(text)
    expect(pills).toEqual(['Maybe', 'Going', 'Interested'])
    expect(text(container.querySelector('.social-day-head'))).toMatch(/^Tomorrow/)
    expect([...container.querySelectorAll('.saved-filter [role="radio"]')].map(text)).toEqual(['All 3', 'Going 1', 'Maybe 1', 'Interested 1'])
    const next = container.querySelector('.saved-next')
    expect(text(next)).toContain('Next up')
    expect(text(next)).toContain('Event 1')
    expect(next.querySelector('a').getAttribute('href')).toBe('/saved?event=1')
    expect(container.querySelector('.saved-row-link').getAttribute('href')).toBe('/saved?event=2')
    expect(text(container.querySelector('.saved-row'))).toContain('Science Center')
  })

  it('narrows by kind from the filter, in the URL, and keeps Next up off Maybe and Interested', async () => {
    const { container, router } = await renderSaved()
    await act(async () => button(container, 'Maybe 1').click())
    expect(router.state.location.search).toBe('?show=maybe')
    expect(titles(container)).toEqual(['Event 2'])
    expect(container.querySelector('.saved-next')).toBeNull()
    await act(async () => button(container, 'All 3').click())
    expect(router.state.location.search).toBe('')
  })

  it('changes a row’s state from its pill, and removes one with Undo', async () => {
    const { container } = await renderSaved('/saved?show=going')
    const row = () => container.querySelector('.saved-row')
    await act(async () => button(row(), 'Going: change or remove').click())
    await act(async () => button(row(), 'Maybe').click())
    await wait(10)
    expect(api.setRsvp).toHaveBeenCalledWith(1, 'interested')
    // Still under Going (it was there when the list settled), now with Maybe's pill.
    expect(titles(container)).toEqual(['Event 1'])
    expect(text(row().querySelector('.saved-state'))).toBe('Maybe')
    expect(text(button(container, 'Going 0'))).toBe('Going 0')

    await act(async () => button(row(), 'Maybe: change or remove').click())
    await act(async () => button(row(), 'Remove from Saved').click())
    await wait(10)
    expect(api.deleteRsvp).toHaveBeenCalledWith(1)
    expect(api.recordInteraction).toHaveBeenCalledWith(1, 'skip')
    expect(row().classList.contains('saved-row-off')).toBe(true)
    expect(text(row())).toContain('Removed')
    await act(async () => button(row(), 'Undo').click())
    await wait(10)
    expect(api.setRsvp).toHaveBeenLastCalledWith(1, 'going')
    expect(text(row().querySelector('.saved-state'))).toBe('Going')
  })

  it('follows decisions made elsewhere, including something newly saved', async () => {
    const { container } = await renderSaved()
    const { publishEventChange } = await import('./eventBus.js')
    await act(async () => publishEventChange({ ...hearted, rsvp_status: 'going' }))
    const row = [...container.querySelectorAll('.saved-row')].find((r) => r.textContent.includes('Event 3'))
    expect(text(row.querySelector('.saved-state'))).toBe('Going')
    await act(async () => publishEventChange(card(4, { days: 1, hour: 9, liked: true })))
    expect(titles(container)).toEqual(['Event 4', 'Event 2', 'Event 1', 'Event 3'])
    expect(text(button(container, 'All 4'))).toBe('All 4')
  })

  it('says how to save things when there is nothing, with the ways to find some', async () => {
    api.getMyPlans.mockResolvedValue({ events: [] })
    const { container } = await renderSaved('/saved?show=maybe')
    const box = container.querySelector('.social-empty')
    expect(text(box)).toContain('Nothing saved yet')
    expect([...box.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual(['/', '/catalog', '/chat'])
    expect(container.querySelector('.saved-filter')).toBeNull()
  })

  it('says a filter is empty, with a way back to everything', async () => {
    api.getMyPlans.mockResolvedValue({ events: [going] })
    const { container, router } = await renderSaved('/saved?show=interested')
    expect(text(container.querySelector('.social-empty'))).toContain('No hearted events')
    await act(async () => button(container, 'Show all saved').click())
    expect(router.state.location.search).toBe('')
    expect(titles(container)).toEqual(['Event 1'])
  })

  it('shows a skeleton while loading, and a failure in plain words with Try again', async () => {
    let fail
    api.getMyPlans.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)))
    const { container } = await renderSaved()
    expect(container.querySelector('.saved-skeleton')).not.toBeNull()
    await act(async () => fail(Object.assign(new Error('Something went wrong on our side. Try again in a moment.'), { status: 500 })))
    await wait(10)
    const box = text(container.querySelector('.social-empty'))
    expect(box).toContain("We couldn't load your saved events.")
    expect(box).toContain('Something went wrong on our side.')
    await act(async () => button(container, 'Try again').click())
    await wait(10)
    expect(titles(container)).toEqual(['Event 2', 'Event 1', 'Event 3'])
  })
})

describe('old addresses', () => {
  beforeEach(() => {
    localStorage.setItem('yardbird.token', `token-${Math.random()}`)
    localStorage.setItem('yardbird.email', 'russ@college.edu')
    localStorage.setItem('yardbird.username', 'russ')
    localStorage.setItem('yardbird.onboarded', 'true')
    api.getMe.mockResolvedValue({ id: 1, email: 'russ@college.edu', username: 'russ', role: 'user', onboarded: true, incoming_requests: 0 })
    api.getMyPlans.mockResolvedValue({ events: [going] })
    api.getFriendsPlans.mockResolvedValue({ events: [] })
    api.getFriends.mockResolvedValue([])
    api.getFriendRequests.mockResolvedValue({ incoming: [], outgoing: [] })
    window.scrollTo = () => {} // ScrollRestoration's; jsdom has none
  })
  afterEach(async () => {
    while (views.length) {
      const { root, container } = views.pop()
      await act(async () => root.unmount())
      container.remove()
    }
    document.body.innerHTML = ''
    localStorage.clear()
    vi.clearAllMocks()
  })

  async function land(path) {
    const { routes } = await import('./App.jsx')
    const router = createMemoryRouter(routes, { initialEntries: [path] })
    await mount(router)
    return router.state.location
  }

  it('sends /mine and Social’s Mine filter to Saved, with the rest of the query and the hash', async () => {
    expect(await land('/mine?event=1#top')).toMatchObject({ pathname: '/saved', search: '?event=1', hash: '#top' })
    expect(await land('/social?who=mine&event=1')).toMatchObject({ pathname: '/saved', search: '?event=1' })
    expect((await land('/social?who=mine&tab=friends')).pathname).toBe('/social')
  })
})
