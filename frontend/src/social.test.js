// Social: the friends' plans (social.js), and the page itself (pages/Social.jsx) against
// a stand-in API: friends' plans by day with the user's own state, a decision published
// elsewhere, the request badge and the requests note on Friends' plans, one friend's
// plans, search as you type, accepting, declining, and removing a friend behind its
// confirmation. The user's own plans are Saved's (saved.test.js).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import { compactTimeRange, startOfDay } from './format.js'
import {
  filterPlans,
  friendError,
  inviteText,
  personState,
  planDay,
  planFriend,
  planLine,
  planWhen,
  plansByFriend,
  plansLabel,
  refreshPlans,
  requestsLine,
  searchQuery,
  settlePlans,
} from './social.js'

const api = vi.hoisted(() => ({
  getMe: vi.fn(),
  getMyPlans: vi.fn(),
  getFriendsPlans: vi.fn(),
  getFriends: vi.fn(),
  getFriendRequests: vi.fn(),
  searchUsers: vi.fn(),
  addFriend: vi.fn(),
  removeFriend: vi.fn(),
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
}))

// Events relative to now, so they are always upcoming: `days` from today at `hour`.
function at(days, hour) {
  const d = startOfDay(new Date())
  d.setDate(d.getDate() + days)
  d.setHours(hour)
  return d
}
function card(id, { days = 1, hour = 18, title = `Event ${id}`, rsvp = 'none', liked = false, friends = [], place = 'Science Center' } = {}) {
  const start = at(days, hour)
  return {
    id,
    title,
    description: '',
    start_time: start.toISOString(),
    end_time: new Date(start.getTime() + 2 * 3600_000).toISOString(),
    location_name: place,
    location_address: null,
    source_id: 'harvard_seas',
    category: 'academic',
    tags: [],
    going_count: friends.length,
    friends_going: friends.map((username, i) => ({ id: 100 + i, username })),
    rsvp_status: rsvp,
    liked,
  }
}

describe('friends’ plans', () => {
  const theirs = [card(3, { days: 3, friends: ['maya'] }), card(2, { days: 2, rsvp: 'going', friends: ['maya', 'sam'] })]

  it('narrows to one friend’s plans', () => {
    expect(filterPlans(theirs, null)).toBe(theirs)
    expect(filterPlans(theirs, 'sam').map((e) => e.id)).toEqual([2])
    expect(filterPlans(theirs, 'maya').map((e) => e.id)).toEqual([3, 2])
    expect(filterPlans(theirs, 'nobody')).toEqual([])
  })

  it('keeps a plan marked Not for me while shown, and lets it go when the page settles', () => {
    const dismissed = { ...theirs[0], dismissed: { rsvp_status: 'none', liked: false } }
    const plans = [dismissed, theirs[1]]
    // Shown again: gone, as a reload would have it (GET /friends/plans leaves it out).
    expect(settlePlans(plans).map((e) => e.id)).toEqual([2])
    expect(settlePlans(theirs)).toBe(theirs)
    expect(refreshPlans(plans, [theirs[1]]).map((e) => e.id)).toEqual([2])
    // A response sent before the dislike landed still lists it: it keeps its mark.
    const early = refreshPlans(plans, theirs)
    expect(early.find((e) => e.id === 3).dismissed).toEqual({ rsvp_status: 'none', liked: false })
    // Saved since (elsewhere): the fresh card wins.
    const saved = refreshPlans(plans, [{ ...theirs[0], rsvp_status: 'going' }, theirs[1]])
    expect(saved.find((e) => e.id === 3).dismissed).toBeUndefined()
    expect(refreshPlans(null, theirs)).toEqual(theirs)
  })

  it('writes the row’s line from the time and the place', () => {
    const event = card(7, { hour: 18, place: 'Science Center Hall C' })
    expect(planWhen(event)).toBe(compactTimeRange(event.start_time, event.end_time))
    expect(planLine(event)).toBe(`${compactTimeRange(event.start_time, event.end_time)} · Science Center Hall C`)
    const allDay = { ...card(8), start_time: at(2, 0).toISOString(), end_time: at(3, 0).toISOString(), location_name: null }
    expect(planLine(allDay)).toBe('All day')
    const online = { ...card(9), tags: ['virtual'] }
    expect(planLine(online)).toMatch(/· Online$/)
    // A multi-day event already running: "Until …", and its date block is today.
    const now = at(0, 12)
    const running = { ...card(10), start_time: at(-2, 0).toISOString(), end_time: at(4, 0).toISOString() }
    expect(planWhen(running, now)).toMatch(/^Until /)
    expect(planDay(running, now).getTime()).toBe(startOfDay(now).getTime())
    expect(planDay(event, now).toISOString()).toBe(event.start_time)
  })
})

describe('friends helpers', () => {
  it('counts each friend’s plans', () => {
    const counts = plansByFriend([card(1, { friends: ['maya', 'sam'] }), card(2, { friends: ['maya'] })])
    expect(counts.get('maya')).toBe(2)
    expect(counts.get('sam')).toBe(1)
    expect(plansLabel(counts.get('nobody'))).toBe('No plans yet')
    expect(plansLabel(1)).toBe('1 plan')
    expect(plansLabel(3)).toBe('3 plans')
  })

  it('turns what was typed into a username query', () => {
    expect(searchQuery('  @Maya ')).toBe('maya')
    expect(searchQuery('ma ya!')).toBe('maya')
    expect(searchQuery('@@')).toBe('')
    expect(searchQuery('a'.repeat(30))).toHaveLength(20)
  })

  it('reads where the user stands with a search result', () => {
    expect(personState({ friendship: 'accepted' })).toBe('friends')
    expect(personState({ friendship: 'pending', direction: 'outgoing' })).toBe('sent')
    expect(personState({ friendship: 'pending', direction: 'incoming' })).toBe('incoming')
    expect(personState({ friendship: 'none' })).toBe('add')
  })

  it('reads one friend’s plans from the URL and says who is asking', () => {
    expect(planFriend('@Maya')).toBe('maya')
    expect(planFriend('x')).toBeNull()
    expect(planFriend(null)).toBeNull()
    expect(requestsLine([])).toBeNull()
    expect(requestsLine([{ username: 'theo' }])).toBe('@theo wants to be friends.')
    expect(requestsLine([{ username: 'theo' }, { username: 'ana' }])).toBe('@theo and 1 other want to be friends.')
    expect(requestsLine([{ username: 'theo' }, { username: 'ana' }, { username: 'li' }])).toBe('@theo and 2 others want to be friends.')
  })

  it('writes the invite', () => {
    expect(inviteText('russ', 'https://yardbird.example')).toBe('Add me on Yardbird: @russ, https://yardbird.example/register')
  })

  it('never shows the backend’s raw words', () => {
    expect(friendError({ status: 409, detail: 'You already asked them' }, 'maya')).toBe('You already asked them.')
    expect(friendError({ status: 409, detail: "You're already friends" }, 'maya')).toBe("You're already friends.")
    expect(friendError({ status: 404, detail: 'No account with this username' }, 'maya')).toBe("There's no one called @maya anymore.")
    expect(friendError({ status: 422, detail: 'You cannot add yourself' })).toMatch(/^That's you/)
    expect(friendError(new TypeError('Failed to fetch'))).toMatch(/^Couldn't reach Yardbird/)
    expect(friendError({ status: 500, detail: 'Traceback…' })).toBe('Something went wrong. Try again in a moment.')
  })
})

// --- The page ------------------------------------------------------------------------

globalThis.IS_REACT_ACT_ENVIRONMENT = true
const views = []
const wait = (ms = 0) => act(() => new Promise((resolve) => setTimeout(resolve, ms)))

async function renderSocial(path = '/social') {
  const [{ AuthProvider }, { default: Social }] = await Promise.all([import('./AuthContext.jsx'), import('./pages/Social.jsx')])
  const router = createMemoryRouter([{ path: '/social', element: h(Social) }, { path: '/', element: h('p', null, 'Discover') }], {
    initialEntries: [path],
  })
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container)
  await act(async () => root.render(h(AuthProvider, null, h(RouterProvider, { router }))))
  await wait(10)
  views.push({ root, container })
  return { container, router }
}

const text = (el) => el.textContent.replace(/\s+/g, ' ').trim()
const button = (container, name) =>
  [...container.querySelectorAll('button')].find((b) => text(b) === name || b.getAttribute('aria-label') === name)

describe('Social page', () => {
  beforeEach(() => {
    localStorage.setItem('yardbird.token', `token-${Math.random()}`) // a fresh remembered slot per test
    localStorage.setItem('yardbird.email', 'russ@college.edu')
    localStorage.setItem('yardbird.username', 'russ')
    api.getMe.mockResolvedValue({ id: 1, email: 'russ@college.edu', username: 'russ', role: 'user', onboarded: true, incoming_requests: 1 })
    api.getFriendsPlans.mockResolvedValue({
      events: [card(3, { days: 1, hour: 20, friends: ['maya'] }), card(4, { days: 2, rsvp: 'going', liked: true, friends: ['maya', 'sam'] })],
    })
    api.getFriends.mockResolvedValue([{ id: 7, username: 'maya' }])
    api.getFriendRequests.mockResolvedValue({ incoming: [{ id: 8, username: 'theo' }], outgoing: [] })
    api.searchUsers.mockResolvedValue([{ id: 9, username: 'mallory', friendship: 'none', direction: null }])
    api.addFriend.mockResolvedValue({ username: 'theo', status: 'accepted' })
    api.removeFriend.mockResolvedValue(null)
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

  it('shows the friends’ plans by day, with the user’s own state where they saved one too', async () => {
    const { container } = await renderSocial()
    // Friends' plans only: the user's own plans are on Saved.
    expect(api.getMyPlans).not.toHaveBeenCalled()
    expect(text(container.querySelector('.social-tabs'))).toContain("Friends' plans")
    const rows = [...container.querySelectorAll('.social-row')]
    expect(rows.map((row) => row.querySelector('.social-row-link').textContent)).toEqual(['Event 3', 'Event 4'])
    expect(rows[0].querySelector('.state-pill')).toBeNull()
    expect(text(rows[0])).toContain('maya going')
    expect(text(rows[1].querySelector('.state-pill'))).toBe('Going')
    expect(text(rows[1])).toContain('2 friends going')
    expect(text(container.querySelector('.social-day-head'))).toMatch(/^Tomorrow/)
    // The rows open the panel through ?event=, keeping the page's own query.
    expect(rows[0].querySelector('.social-row-link').getAttribute('href')).toBe('/social?event=3')
    // No All · Mine · Friends' chips any more.
    expect(container.querySelector('.social-chips')).toBeNull()
  })

  it('follows a decision made elsewhere', async () => {
    const { container } = await renderSocial()
    const { publishEventChange } = await import('./eventBus.js')
    await act(async () => publishEventChange({ ...card(3, { days: 1, hour: 20, friends: ['maya'] }), rsvp_status: 'interested', liked: true }))
    const row = [...container.querySelectorAll('.social-row')].find((r) => r.textContent.includes('Event 3'))
    expect(text(row.querySelector('.state-pill'))).toBe('Maybe')
  })

  it('says the friends’ plans are empty with a way on, and where the user’s own plans went', async () => {
    api.getFriendsPlans.mockResolvedValue({ events: [] })
    api.getFriends.mockResolvedValue([])
    const { container } = await renderSocial()
    const box = container.querySelector('.social-empty')
    expect(text(box)).toContain('See where your friends are going')
    expect(text(box)).toContain('Your own plans are in Saved.')
    expect(button(box, 'Add friends')).toBeTruthy()
    expect(box.querySelector('a[href="/saved"]')).not.toBeNull()
  })

  it('tells Plans about a friend request, and Review opens Friends', async () => {
    const { container, router } = await renderSocial()
    const note = container.querySelector('.social-requests-note')
    expect(text(note)).toContain('@theo wants to be friends.')
    await act(async () => button(note, 'Review').click())
    expect(router.state.location.search).toBe('?tab=friends')
    expect(text(container.querySelector('[aria-labelledby="social-requests"]'))).toContain('@theo')
  })

  it('says why a plans load failed in plain words', async () => {
    api.getFriendsPlans.mockRejectedValue(Object.assign(new Error('Internal Server Error'), { status: 500 }))
    const { container } = await renderSocial()
    const box = text(container.querySelector('.social-empty'))
    expect(box).toContain("We couldn't load your friends' plans.")
    expect(box).toContain('Something went wrong. Try again in a moment.')
    expect(box).not.toContain('Internal Server Error')
  })

  it('shows the requests on the Friends switch and accepts one', async () => {
    const { container } = await renderSocial('/social?tab=friends')
    expect(text(container.querySelector('.social-tab-badge'))).toBe('1')
    const requests = container.querySelector('[aria-labelledby="social-requests"]')
    expect(text(requests)).toContain('@theo')
    api.getFriends.mockResolvedValue([{ id: 7, username: 'maya' }, { id: 8, username: 'theo' }])
    api.getFriendRequests.mockResolvedValue({ incoming: [], outgoing: [] })
    await act(async () => button(requests, 'Accept').click())
    await wait(10)
    expect(api.addFriend).toHaveBeenCalledWith('theo')
    expect(container.querySelector('[aria-labelledby="social-requests"]')).toBeNull()
    expect(container.querySelector('.social-tab-badge')).toBeNull()
    expect(text(container.querySelector('.social-notice'))).toContain('You and @theo are friends now')
    // Friends' plans reload too: a new friend brings theirs.
    expect(api.getFriendsPlans).toHaveBeenCalledTimes(2)
    const names = [...container.querySelectorAll('[aria-labelledby="social-friends"] .social-person-name')].map(text)
    expect(names).toEqual(['@maya', '@theo'])
  })

  it('counts each friend’s plans, and shows just theirs from there', async () => {
    const { container, router } = await renderSocial('/social?tab=friends')
    // The user's own row first: their handle and the invite.
    expect(text(container.querySelector('.social-me'))).toContain('@russ')
    expect(button(container.querySelector('.social-me'), 'Copy invite')).toBeTruthy()
    const maya = [...container.querySelectorAll('.social-person')].find((row) => row.textContent.includes('@maya'))
    const plans = maya.querySelector('.social-person-plans')
    expect(text(plans)).toMatch(/^2 plans/)
    await act(async () => plans.click())
    expect(router.state.location.search).toBe('?friend=maya')
    expect([...container.querySelectorAll('.social-row-link')].map((a) => a.textContent)).toEqual(['Event 3', 'Event 4'])
    // A friend with fewer: just theirs.
    await act(async () => router.navigate('/social?friend=sam'))
    expect([...container.querySelectorAll('.social-row-link')].map((a) => a.textContent)).toEqual(['Event 4'])
    // The friend's chip clears it, back to everyone's.
    await act(async () => container.querySelector('.social-chip-friend').click())
    expect(router.state.location.search).toBe('')
    expect(container.querySelectorAll('.social-row')).toHaveLength(2)
    expect(container.querySelector('.social-chips')).toBeNull()
  })

  it('confirms a declined request, and the next search clears it', async () => {
    const { container } = await renderSocial('/social?tab=friends')
    api.getFriendRequests.mockResolvedValue({ incoming: [], outgoing: [] })
    await act(async () => button(container.querySelector('[aria-labelledby="social-requests"]'), 'Decline').click())
    await wait(10)
    expect(api.removeFriend).toHaveBeenCalledWith('theo')
    expect(text(container.querySelector('.social-notice'))).toBe("Declined @theo's request.")
    const input = container.querySelector('.social-search input')
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
    await act(async () => {
      setValue.call(input, 'mal')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.querySelector('.social-notice')).toBeNull()
  })

  it('searches as the user types, a quarter second after the last key', async () => {
    const { container } = await renderSocial('/social?tab=friends')
    const input = container.querySelector('.social-search input')
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set
    await act(async () => {
      setValue.call(input, '@Mal')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(api.searchUsers).not.toHaveBeenCalled()
    await wait(300)
    expect(api.searchUsers).toHaveBeenCalledWith('mal')
    const results = container.querySelector('.social-results')
    expect(text(results)).toContain('@mallory')
    // The lists step aside while a query is there.
    expect(container.querySelector('[aria-labelledby="social-friends"]')).toBeNull()
    api.addFriend.mockRejectedValueOnce(Object.assign(new Error('You already asked them'), { status: 409, detail: 'You already asked them' }))
    await act(async () => button(results, 'Add').click())
    await wait(10)
    expect(text(container.querySelector('.social-notice-error'))).toBe('You already asked them.')
  })

  it('removes a friend only after the confirmation', async () => {
    const { container } = await renderSocial('/social?tab=friends')
    await act(async () => button(container, 'More for @maya').click())
    await act(async () => button(container, 'Remove friend').click())
    const dialog = document.querySelector('[role="dialog"]')
    expect(text(dialog)).toContain('Remove @maya?')
    expect(api.removeFriend).not.toHaveBeenCalled()
    api.getFriends.mockResolvedValue([])
    await act(async () => button(dialog, 'Remove').click())
    await wait(10)
    expect(api.removeFriend).toHaveBeenCalledWith('maya')
    expect(text(container.querySelector('[aria-labelledby="social-friends"]'))).toContain('No friends yet')
  })
})
