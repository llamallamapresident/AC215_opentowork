// The daily picks pop-up (components/DailyPicks.jsx, PromoCard.jsx) against a fake API:
// when it opens by itself and when it only offers the pill, ?picks=1, the one-a-day
// POST, seen marking, the three answers and what follows each, the done card, and that
// its arrow keys never reach the page behind.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Fragment, StrictMode, act, createElement as h, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Outlet, RouterProvider, createMemoryRouter, useLocation } from 'react-router-dom'

const api = vi.hoisted(() => ({
  getDailyPicks: vi.fn(),
  makeDailyPicks: vi.fn(),
  markDailyPicksSeen: vi.fn(),
  setRsvp: vi.fn(),
  deleteRsvp: vi.fn(),
  recordInteraction: vi.fn(),
}))
vi.mock('./api.js', () => ({ default: api }))
vi.mock('./AuthContext.jsx', () => ({ useAuth: () => ({ session: { email: 'maya@college.edu', token: 't' } }) }))

const { DailyPicksGate, doneWords, resetDailyPicks } = await import('./components/DailyPicks.jsx')
const { publishEventChange } = await import('./eventBus.js')
const { CALM_WINDOW_MS } = await import('./picks.js')

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const event = (id, extra = {}) => ({
  id, title: `Event ${id}`, description: `All about event ${id}.`, category: 'arts', start_time: '2026-11-20T23:00:00Z',
  end_time: null, location_name: 'Sanders Theatre', source_id: 'harvard_gazette', source_url: `https://example.org/${id}`,
  tags: [], going_count: 4, friends_going: [], rsvp_status: 'none', liked: false, ...extra,
})
const pick = (id, extra) => ({ event: event(id, extra), why: `You would like event ${id}.`, via: 'taste' })
const day = (extra = {}) => ({
  status: 'ready', mode: 'ai', seen: false, personalized: true, for_day: '2026-11-18', generated_at: '2026-11-18T14:00:00Z',
  refreshes_left: 3, picks: [pick(1), pick(2), pick(3)], ...extra,
})

let view = null

function Frame() {
  const location = useLocation()
  return h(Fragment, null, h(DailyPicksGate), h(Outlet), h('output', { id: 'where' }, location.pathname + location.search))
}

/** As Layout mounts it: with the top bar's slot for the pill to dock in. */
function ShellFrame() {
  const [slot, setSlot] = useState(null)
  return h(Fragment, null, h('header', { className: 'topbar' }, h('div', { className: 'topbar-slot', ref: setSlot })), h(DailyPicksGate, { pillSlot: slot }), h(Outlet))
}

async function renderAt(path, { strict = false, shell = false } = {}) {
  const page = (name) => h('p', null, name)
  const router = createMemoryRouter(
    [{ path: '/', element: h(shell ? ShellFrame : Frame), children: [
      { index: true, element: page('Discover') },
      { path: 'catalog', element: page('Catalog') },
      { path: 'chat', element: page('Chat') },
      { path: 'manage', element: page('Admin') },
    ] }],
    { initialEntries: [path] },
  )
  const container = document.createElement('div')
  container.id = 'root'
  document.body.appendChild(container)
  const root = createRoot(container)
  const app = h(RouterProvider, { router })
  await act(async () => root.render(strict ? h(StrictMode, null, app) : app))
  view = { root, container, router }
  return view
}

const wait = (ms) => act(async () => {
  await vi.advanceTimersByTimeAsync(ms)
})
const dialog = () => document.querySelector('[role="dialog"]')
const title = () => dialog()?.querySelector('.promo-title')?.textContent
const where = () => document.getElementById('where').textContent
const pill = () => document.querySelector('.promo-pill')
function button(name, within = document.body) {
  const found = [...within.querySelectorAll('button, a')].find((el) => (el.getAttribute('aria-label') ?? el.textContent).trim() === name || el.textContent.trim() === name)
  if (!found) throw new Error(`No button "${name}"`)
  return found
}
const click = (el) => act(async () => {
  el.click()
})

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance', 'Date'] })
  vi.setSystemTime(new Date('2026-11-18T15:00:00Z'))
  for (const fn of Object.values(api)) fn.mockReset()
  api.getDailyPicks.mockResolvedValue(day())
  api.makeDailyPicks.mockResolvedValue(day())
  api.markDailyPicksSeen.mockResolvedValue(null)
  api.setRsvp.mockResolvedValue({})
  api.deleteRsvp.mockResolvedValue(null)
  api.recordInteraction.mockResolvedValue({})
})

afterEach(async () => {
  if (view) {
    await act(async () => view.root.unmount())
    view.container.remove()
    view = null
  }
  resetDailyPicks()
  localStorage.clear()
  vi.useRealTimers()
})

describe('opening by itself', () => {
  it('opens at a calm moment on Discover, starting at the first pick, and marks the day seen', async () => {
    await renderAt('/')
    expect(dialog()).toBeNull() // never before the page has shown
    await wait(700)
    expect(dialog()).not.toBeNull()
    expect(title()).toBe('Event 1')
    expect(document.activeElement).toBe(dialog().querySelector('.promo-title')) // reading starts at the title, not a button
    expect(dialog().textContent).toContain('Picked for you today')
    expect(dialog().textContent).toContain('1 of 3')
    // No photo: the art is the date as a poster (EventArt), hidden from screen readers.
    const poster = dialog().querySelector('.promo-art .art-face')
    expect(poster.getAttribute('aria-hidden')).toBe('true')
    expect(poster.querySelector('.art-date-day').textContent).toBe(String(new Date('2026-11-20T23:00:00Z').getDate()))
    expect(api.markDailyPicksSeen).toHaveBeenCalledTimes(1)
    expect(api.makeDailyPicks).not.toHaveBeenCalled() // GET had today's set
  })

  it('docks the pill in the top bar when there is one', async () => {
    await renderAt('/catalog', { shell: true })
    await act(async () => window.dispatchEvent(new Event('pointerdown')))
    await wait(700)
    expect(dialog()).toBeNull()
    expect(pill().closest('.topbar-slot')).not.toBeNull()
    expect(pill().closest('.promo-pill-docked')).not.toBeNull()
  })

  it('offers the pill instead when the user is already busy, and the pill opens it', async () => {
    await renderAt('/catalog')
    await act(async () => window.dispatchEvent(new Event('pointerdown')))
    await wait(700)
    expect(dialog()).toBeNull()
    expect(pill().textContent).toContain("Today's picks")
    expect(pill().textContent).toContain('3')
    expect(api.markDailyPicksSeen).not.toHaveBeenCalled()

    await click(button("Today's picks: 3 waiting"))
    expect(where()).toBe('/catalog?picks=1')
    expect(title()).toBe('Event 1')
    expect(pill()).toBeNull()

    await click(button("Close today's picks"))
    await wait(500)
    expect(where()).toBe('/catalog')
    expect(dialog()).toBeNull()
    // Closed with all three still open: it shrinks into the pill, and never opens by itself again today.
    expect(pill().textContent).toContain('3')
    await act(async () => view.router.navigate('/'))
    await wait(700)
    expect(dialog()).toBeNull()
    expect(pill()).not.toBeNull()
  })

  it('waits for picks the model takes a few seconds to make, while nobody touches the page', async () => {
    api.getDailyPicks.mockResolvedValue(day({ status: 'none', mode: null, generated_at: null, picks: [] }))
    api.makeDailyPicks.mockImplementation(() => new Promise((resolve) => setTimeout(() => resolve(day()), 3000)))
    await renderAt('/')
    await wait(2000)
    expect(dialog()).toBeNull()
    await wait(1100)
    expect(title()).toBe('Event 1')
  })

  it('stays away when the picks come too late, and the pill can be waved away for the day', async () => {
    api.getDailyPicks.mockImplementation(() => new Promise((resolve) => setTimeout(() => resolve(day()), CALM_WINDOW_MS + 500)))
    await renderAt('/')
    await wait(CALM_WINDOW_MS + 600)
    expect(dialog()).toBeNull()
    await click(button('Not now: hide today\'s picks'))
    expect(pill()).toBeNull()
    expect(JSON.parse(localStorage.getItem('yardbird.picks.maya@college.edu'))).toMatchObject({ day: '2026-11-18', dismissed: true })
  })

  it('never opens by itself on Chat (no pill there either), but ?picks=1 opens it', async () => {
    await renderAt('/chat')
    await wait(700)
    expect(dialog()).toBeNull()
    expect(pill()).toBeNull()
    await act(async () => view.router.navigate('/chat?picks=1'))
    await wait(50)
    expect(title()).toBe('Event 1')
  })

  it('does not open over an event someone is reading', async () => {
    await renderAt('/catalog?event=5')
    await wait(700)
    expect(dialog()).toBeNull()
    expect(pill()).not.toBeNull()
  })

  it('stays silent while switched off, but ?picks=1 still opens it', async () => {
    localStorage.setItem('yardbird.popup', 'off')
    await renderAt('/')
    await wait(700)
    expect(dialog()).toBeNull()
    expect(pill()).toBeNull()
    await act(async () => view.router.navigate('/?picks=1'))
    await wait(50)
    expect(title()).toBe('Event 1')
  })

  it('never shows in the admin area, not even from ?picks=1', async () => {
    await renderAt('/manage?picks=1')
    await wait(700)
    expect(dialog()).toBeNull()
    expect(api.getDailyPicks).not.toHaveBeenCalled()
  })

  it('makes the day’s picks once when there are none, however often React mounts it', async () => {
    api.getDailyPicks.mockResolvedValue(day({ status: 'none', mode: null, generated_at: null, picks: [] }))
    await renderAt('/', { strict: true })
    await wait(700)
    expect(api.makeDailyPicks).toHaveBeenCalledTimes(1)
    expect(api.makeDailyPicks).toHaveBeenCalledWith()
    expect(title()).toBe('Event 1')
  })
})

describe('inside the pop-up', () => {
  it('moves between picks with the arrow keys, which never reach the page behind', async () => {
    const behind = vi.fn()
    window.addEventListener('keydown', behind)
    try {
      await renderAt('/?picks=1')
      await wait(50)
      const heading = dialog().querySelector('.promo-title')
      await act(async () => heading.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
      expect(title()).toBe('Event 2')
      expect(dialog().textContent).toContain('Pick 2 of 3')
      await act(async () => dialog().querySelector('.promo-title').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true })))
      expect(title()).toBe('Event 1')
      expect(behind).not.toHaveBeenCalled()
    } finally {
      window.removeEventListener('keydown', behind)
    }
  })

  it('has labelled Previous and Next buttons that stop at the ends', async () => {
    await renderAt('/?picks=1')
    await wait(50)
    const prev = () => dialog().querySelector('button[aria-label="Previous pick"]')
    const next = () => dialog().querySelector('button[aria-label="Next pick"]')
    expect(next().textContent).toContain('Next')
    expect(prev().disabled).toBe(true) // the first pick: nothing before it
    await act(async () => next().click())
    expect(title()).toBe('Event 2')
    expect(dialog().textContent).toContain('Pick 2 of 3')
    expect(prev().disabled).toBe(false)
    expect(document.activeElement).toBe(next()) // focus stays, so Next can be pressed again
    await act(async () => next().click())
    expect(title()).toBe('Event 3')
    expect(next().disabled).toBe(true) // the last pick: no wrapping back to the first
    // → on the last pick stays there too.
    await act(async () => dialog().querySelector('.promo-title').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(title()).toBe('Event 3')
    await act(async () => prev().click())
    expect(title()).toBe('Event 2')
  })

  it("I'll go saves the RSVP and moves on to the next pick", async () => {
    await renderAt('/?picks=1')
    await wait(50)
    await click(button("I'll go"))
    expect(api.setRsvp).toHaveBeenCalledWith(1, 'going')
    expect(api.recordInteraction).toHaveBeenCalledWith(1, 'like')
    expect(button('Going')).toBeTruthy() // the state, before it moves on
    await wait(1000)
    expect(title()).toBe('Event 2')
  })

  it('Not for me says "Hidden · Undo" for five seconds; Undo keeps the pick, else it moves on', async () => {
    await renderAt('/?picks=1')
    await wait(50)
    await click(button('Not for me'))
    expect(api.recordInteraction).toHaveBeenLastCalledWith(1, 'dislike')
    expect(dialog().querySelector('.promo-undo').textContent).toContain('Hidden')
    await click(button('Undo'))
    expect(api.recordInteraction).toHaveBeenLastCalledWith(1, 'skip')
    await wait(6000)
    expect(title()).toBe('Event 1')
    expect(dialog().querySelector('.promo-undo')).toBeNull()

    await click(button('Not for me'))
    await wait(4000)
    expect(title()).toBe('Event 1')
    await wait(1200)
    expect(title()).toBe('Event 2')
  })

  it('opens Details in place, and Open in Catalog closes it and goes there', async () => {
    await renderAt('/?picks=1')
    await wait(50)
    const details = dialog().querySelector('.promo-details')
    expect(details.hidden).toBe(true)
    await click(button('Details'))
    expect(details.hidden).toBe(false)
    expect(details.textContent).toContain('All about event 1.')
    expect(details.textContent).toContain('Harvard Gazette')
    await click(button('Open in Catalog'))
    await wait(500)
    expect(where()).toBe('/catalog?event=1')
    expect(dialog()).toBeNull()
  })

  it('skips a pick decided elsewhere', async () => {
    await renderAt('/catalog')
    await act(async () => window.dispatchEvent(new Event('pointerdown')))
    await wait(700)
    await act(async () => publishEventChange({ ...event(1), rsvp_status: 'going', liked: true }))
    expect(pill().textContent).toContain('2')
    await act(async () => view.router.navigate('/catalog?picks=1'))
    await wait(50)
    expect(title()).toBe('Event 2')
    expect(dialog().textContent).toContain('1 of 2')
  })

  it('after the last pick, offers more picks (never a promised number), and shows them', async () => {
    api.getDailyPicks.mockResolvedValue(day({ picks: [pick(1)] }))
    api.makeDailyPicks.mockResolvedValue(day({ generated_at: '2026-11-18T16:00:00Z', refreshes_left: 2, picks: [pick(4), pick(5)] }))
    await renderAt('/?picks=1')
    await wait(50)
    expect(dialog().querySelector('.promo-pager')).toBeNull() // one pick: no pager
    await click(button('Interested'))
    expect(api.recordInteraction).toHaveBeenCalledWith(1, 'like')
    await wait(800)
    expect(title()).toBe("You've handled today's picks")
    expect(dialog().querySelector('.promo-done-summary').textContent).toBe('1 interested')
    expect(dialog().textContent).toContain('Want a few more now?') // not "come back tomorrow" beside Get more picks
    expect(dialog().textContent).not.toMatch(/three|3 more/) // a fresh set may hold fewer than three
    await click(button('Get more picks'))
    expect(api.makeDailyPicks).toHaveBeenCalledWith({ refresh: true })
    expect(title()).toBe('Event 4')
    expect(dialog().textContent).toContain('1 of 2')
  })

  it('reopened after every pick was answered (the server leaves them out), still offers more', async () => {
    api.getDailyPicks.mockResolvedValue(day({ seen: true, picks: [] }))
    await renderAt('/?picks=1')
    await wait(50)
    expect(title()).toBe("You're all caught up") // not "No picks for today yet"
    expect(button('Get more picks')).toBeTruthy()
  })

  it('says so when asking for more finds nothing else that fits', async () => {
    api.getDailyPicks.mockResolvedValue(day({ picks: [pick(1, { liked: true })] }))
    api.makeDailyPicks.mockResolvedValue(day({ generated_at: '2026-11-18T16:00:00Z', refreshes_left: 2, picks: [] }))
    await renderAt('/?picks=1')
    await wait(50)
    await click(button('Get more picks'))
    expect(title()).toBe("That's everything for now")
    expect(() => button('Get more picks')).toThrow()
  })

  it('shows the date poster at once and the photo whole over it once it loads', async () => {
    api.getDailyPicks.mockResolvedValue(day({ picks: [pick(1, { image_url: 'https://example.org/poster.jpg' })] }))
    await renderAt('/?picks=1')
    await wait(50)
    const art = dialog().querySelector('.promo-art')
    expect(art.querySelector('.art-date')).not.toBeNull() // never a bare band while the photo loads
    expect(art.classList.contains('art-photo-in')).toBe(false)
    const photo = art.querySelector('img.art-photo')
    expect(photo.getAttribute('loading')).toBe('eager')
    expect(art.querySelector('img.art-backdrop')).not.toBeNull() // whole, over a blurred copy
    await act(async () => photo.dispatchEvent(new Event('load')))
    expect(art.classList.contains('art-photo-in')).toBe(true)
    await act(async () => photo.dispatchEvent(new Event('error')))
    expect(art.querySelector('img.art-photo')).toBeNull() // a failed photo leaves the art
    expect(art.classList.contains('art-bare')).toBe(true)
  })

  it('shows the done card at once when every pick is handled, without Get more picks at the daily limit', async () => {
    api.getDailyPicks.mockResolvedValue(day({ refreshes_left: 0, picks: [pick(1, { liked: true })] }))
    await renderAt('/?picks=1')
    await wait(50)
    expect(title()).toBe("You're all caught up") // answered on an earlier opening
    expect(() => button('Get more picks')).toThrow()
    expect(dialog().textContent).toContain('Come back tomorrow for new picks')
    await click(button('Ask in Chat'))
    await wait(500)
    expect(where()).toBe('/chat')
  })

  it('says "Popular this week" for the model-free fallback', async () => {
    api.getDailyPicks.mockResolvedValue(day({ status: 'none', mode: null, picks: [] }))
    api.makeDailyPicks.mockResolvedValue(day({ mode: 'fallback', generated_at: null }))
    await renderAt('/?picks=1')
    await wait(50)
    expect(dialog().textContent).toContain('Popular this week')
    expect(dialog().textContent).not.toContain('Picked for you today')
  })

  it('offers a retry when today’s picks cannot be loaded', async () => {
    api.getDailyPicks.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await renderAt('/?picks=1')
    await wait(50)
    expect(title()).toBe("Couldn't load today's picks")
    await click(button('Try again'))
    await wait(50)
    expect(title()).toBe('Event 1')
  })
})

describe("the done card's words", () => {
  it('cheers only when something was a yes, never after every pick was turned down', () => {
    expect(doneWords({ refreshesLeft: 2 }).text).toMatch(/^Nice\. Want a few more now\?/)
    const none = doneWords({ allHidden: true, refreshesLeft: 2 })
    expect(none.text).not.toMatch(/Nice/)
    expect(none.text).toMatch(/^None of these were for you\. Want a few more now\?/)
    expect(doneWords({ allHidden: true, refreshesLeft: 0 }).text).toMatch(/Come back tomorrow/)
    expect(doneWords({ caughtUp: true, allHidden: true, refreshesLeft: 1 }).title).toBe("You're all caught up")
  })
})
