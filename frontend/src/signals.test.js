// The implicit-signal pipeline: the dwell clock's honesty rules (pauses, the cap),
// the queue's batching and coalescing, and the tracker's idle, tab-hide and
// dialog-over-the-page behavior.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearSession, saveSession } from './auth.js'

vi.mock('./api.js', () => ({
  default: { postSignals: vi.fn(() => Promise.resolve(null)) },
  USE_MOCK: false,
}))

// Whether a dialog is open (Modal.jsx isModalOpen), set by each test. The tracker hears
// of a change the way it does in the app: the page behind a dialog turns inert.
const modal = vi.hoisted(() => ({ open: false }))
vi.mock('./components/Modal.jsx', () => ({ isModalOpen: () => modal.open }))

// A hand-driven IntersectionObserver: tests call FakeObserver.show/hide.
class FakeObserver {
  constructor(cb) {
    this.cb = cb
    FakeObserver.last = this
  }
  observe() {}
  unobserve() {}
  static show(el, ratio = 1) {
    FakeObserver.last.cb([{ target: el, intersectionRatio: ratio }])
  }
  static hide(el) {
    FakeObserver.last.cb([{ target: el, intersectionRatio: 0 }])
  }
}

let signals
let api

beforeEach(async () => {
  vi.useFakeTimers()
  localStorage.clear()
  globalThis.IntersectionObserver = FakeObserver
  vi.resetModules() // fresh queue, watcher and mock per test
  api = (await import('./api.js')).default
  signals = await import('./signals.js')
  saveSession({ token: 'test-token', email: 'a@college.edu' })
})

afterEach(() => {
  signals._reset()
  vi.useRealTimers()
  clearSession()
  delete globalThis.IntersectionObserver
  modal.open = false
  document.getElementById('app-root')?.remove()
})

/** Every signal posted so far, across batches. */
const posted = () => api.postSignals.mock.calls.flatMap(([batch]) => batch)

describe('DwellClock', () => {
  it('accumulates only while running', () => {
    const clock = new signals.DwellClock()
    clock.start(1000)
    clock.pause(4000)
    clock.start(10000)
    expect(clock.take(12000)).toBe(5000) // 3s + 2s; the 6s pause does not count
  })

  it('caps one continuous look at VIEW_CAP_MS', () => {
    const clock = new signals.DwellClock()
    clock.start(0)
    expect(clock.take(10 * 60 * 1000)).toBe(signals.VIEW_CAP_MS)
  })

  it('starts over after take()', () => {
    const clock = new signals.DwellClock()
    clock.start(0)
    clock.take(2000)
    clock.start(5000)
    expect(clock.take(6000)).toBe(1000)
  })
})

describe('the queue', () => {
  it('batches and flushes after FLUSH_MS', async () => {
    signals.recordSignal({ event_id: 1, kind: 'impression', surface: 'catalog', position: 0 })
    signals.recordSignal({ event_id: 2, kind: 'detail', surface: 'panel' })
    expect(api.postSignals).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(signals.FLUSH_MS)
    expect(api.postSignals).toHaveBeenCalledTimes(1)
    expect(api.postSignals.mock.calls[0][0]).toHaveLength(2)
  })

  it('coalesces dwell rows for the same card and surface', () => {
    const merged = signals.coalesce([
      { event_id: 1, kind: 'dwell', ms: 1000, surface: 'deck', position: 0 },
      { event_id: 1, kind: 'impression', surface: 'deck', position: 0 },
      { event_id: 1, kind: 'dwell', ms: 500, surface: 'deck', position: 1 },
      { event_id: 1, kind: 'dwell', ms: 200, surface: 'catalog', position: 2 },
    ])
    const dwells = merged.filter((s) => s.kind === 'dwell')
    expect(dwells).toHaveLength(2) // deck summed, catalog separate
    expect(dwells.find((s) => s.surface === 'deck')).toMatchObject({ ms: 1500, position: 1 })
    expect(merged.filter((s) => s.kind === 'impression')).toHaveLength(1)
  })

  it('drops signals when signed out', async () => {
    clearSession()
    signals.recordSignal({ event_id: 1, kind: 'impression', surface: 'catalog' })
    await vi.advanceTimersByTimeAsync(signals.FLUSH_MS)
    expect(api.postSignals).not.toHaveBeenCalled()
  })

  it('caps the queue', async () => {
    for (let i = 0; i < signals.QUEUE_CAP + 50; i += 1) {
      signals.recordSignal({ event_id: i, kind: 'detail', surface: 'panel' })
    }
    signals.flush()
    expect(api.postSignals.mock.calls[0][0]).toHaveLength(signals.QUEUE_CAP)
  })
})

describe('the tracker', () => {
  function card(eventId = 7) {
    const el = document.createElement('div')
    const exits = []
    const unwatch = signals.watchCard(el, {
      eventId,
      surface: 'deck',
      position: 3,
      onExit: (ms, total) => exits.push([ms, total]),
    })
    return { el, exits, unwatch }
  }

  it('sends one impression and the dwell when the card leaves', async () => {
    const { el } = card()
    FakeObserver.show(el)
    FakeObserver.hide(el)
    await vi.advanceTimersByTimeAsync(1) // the hide happened at the same instant: too short
    FakeObserver.show(el) // back in view: no second impression
    await vi.advanceTimersByTimeAsync(2000)
    FakeObserver.hide(el)
    signals.flush()
    const sent = posted()
    expect(sent.filter((s) => s.kind === 'impression')).toHaveLength(1)
    const dwell = sent.find((s) => s.kind === 'dwell')
    expect(dwell).toMatchObject({ event_id: 7, surface: 'deck', position: 3 })
    expect(dwell.ms).toBe(2000)
  })

  it('pauses the clock after IDLE_MS without activity', async () => {
    const { el } = card()
    FakeObserver.show(el)
    // 30s of stillness pauses the clock; 60 more seconds must not count.
    await vi.advanceTimersByTimeAsync(signals.IDLE_MS + 60_000)
    FakeObserver.hide(el)
    signals.flush()
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(signals.IDLE_MS)
  })

  it('resumes counting when the user moves again', async () => {
    const { el } = card()
    FakeObserver.show(el)
    await vi.advanceTimersByTimeAsync(signals.IDLE_MS + 60_000) // idle: paused at 30s
    window.dispatchEvent(new Event('pointermove')) // back: clock resumes
    await vi.advanceTimersByTimeAsync(5_000)
    FakeObserver.hide(el)
    signals.flush()
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(signals.IDLE_MS + 5_000)
  })

  it('reports and flushes with keepalive when the tab hides', async () => {
    const { el, exits } = card()
    FakeObserver.show(el)
    await vi.advanceTimersByTimeAsync(4_000)
    Object.defineProperty(document, 'hidden', { value: true, configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    expect(api.postSignals).toHaveBeenCalledTimes(1)
    expect(api.postSignals.mock.calls[0][1]).toMatchObject({ keepalive: true })
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(4_000)
    expect(exits).toEqual([]) // the clock stopped; the user did not move on from the card
    Object.defineProperty(document, 'hidden', { value: false, configurable: true })
  })

  it('unwatch reports the remaining dwell, and is not an exit', async () => {
    const { el, unwatch, exits } = card()
    FakeObserver.show(el)
    await vi.advanceTimersByTimeAsync(1_500)
    unwatch()
    signals.flush()
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(1_500)
    expect(exits).toEqual([]) // a re-render or leaving the page is not moving on
  })

  it('tells the surface the whole look at a card, across re-renders and returns', async () => {
    const first = card()
    FakeObserver.show(first.el)
    await vi.advanceTimersByTimeAsync(20_000) // a read, short of the idle pause
    first.unwatch() // re-rendered at a new position: watched afresh
    const second = card()
    FakeObserver.show(second.el)
    await vi.advanceTimersByTimeAsync(2_000)
    FakeObserver.hide(second.el) // a short last stretch, after a long read
    expect(first.exits).toEqual([])
    expect(second.exits).toEqual([[2_000, 22_000]])
  })

  it('the React hook hands the surface the whole look too', async () => {
    // The deck goes through useCardSignals, not watchCard: a wrapper that dropped the
    // total made every glance fail isPass, so no pass was ever sent.
    const React = await import('react')
    const { createRoot } = await import('react-dom/client')
    globalThis.IS_REACT_ACT_ENVIRONMENT = true
    const exits = []
    function Card() {
      const ref = React.useRef(null)
      signals.useCardSignals(ref, { eventId: 9, surface: 'deck', position: 0, onExit: (ms, total) => exits.push([ms, total]) })
      return React.createElement('div', { ref })
    }
    const host = document.createElement('div')
    const root = createRoot(host)
    await React.act(async () => root.render(React.createElement(Card)))
    FakeObserver.show(host.firstChild)
    await vi.advanceTimersByTimeAsync(2_000)
    FakeObserver.hide(host.firstChild)
    expect(exits).toEqual([[2_000, 2_000]])
    await React.act(async () => root.unmount())
  })
})

describe('under a dialog', () => {
  // The app's root, which a Modal makes inert while it is open.
  function appRoot() {
    let root = document.getElementById('app-root')
    if (!root) {
      root = document.createElement('div')
      root.id = 'app-root'
      document.body.appendChild(root)
    }
    return root
  }
  async function openDialog() {
    modal.open = true
    appRoot().setAttribute('inert', '')
    await vi.advanceTimersByTimeAsync(0) // the observer reports in a microtask
  }
  async function closeDialog() {
    modal.open = false
    appRoot().removeAttribute('inert')
    await vi.advanceTimersByTimeAsync(0)
  }
  function card(eventId = 7) {
    const el = document.createElement('div')
    appRoot().appendChild(el)
    const exits = []
    signals.watchCard(el, { eventId, surface: 'deck', position: 0, onExit: (ms, total) => exits.push([ms, total]) })
    return { el, exits }
  }

  it('stops the clock while a dialog covers the card, and starts it again when it goes', async () => {
    const { el } = card()
    FakeObserver.show(el)
    await vi.advanceTimersByTimeAsync(2_000)
    await openDialog() // the daily picks open over the deck
    await vi.advanceTimersByTimeAsync(10_000) // the card is still "in view" to the observer
    await closeDialog()
    await vi.advanceTimersByTimeAsync(1_000)
    FakeObserver.hide(el)
    signals.flush()
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(3_000)
  })

  it('a card that comes into view under a dialog makes its impression only once the dialog is gone', async () => {
    await openDialog()
    const { el } = card(8)
    FakeObserver.show(el)
    await vi.advanceTimersByTimeAsync(5_000)
    signals.flush()
    expect(posted()).toEqual([])
    await closeDialog()
    await vi.advanceTimersByTimeAsync(2_000)
    FakeObserver.hide(el)
    signals.flush()
    const sent = posted()
    expect(sent.filter((s) => s.kind === 'impression')).toEqual([{ event_id: 8, kind: 'impression', surface: 'deck', position: 0 }])
    expect(sent.find((s) => s.kind === 'dwell').ms).toBe(2_000)
  })

  it('an idle user coming back under a dialog does not restart the clock', async () => {
    const { el } = card()
    FakeObserver.show(el)
    await vi.advanceTimersByTimeAsync(signals.IDLE_MS + 1_000) // idle: paused at 30 s
    await openDialog()
    window.dispatchEvent(new Event('pointermove')) // activity inside the dialog
    await vi.advanceTimersByTimeAsync(5_000)
    FakeObserver.hide(el)
    signals.flush()
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(signals.IDLE_MS)
  })

  it('the React hook stops counting too', async () => {
    const React = await import('react')
    const { createRoot } = await import('react-dom/client')
    globalThis.IS_REACT_ACT_ENVIRONMENT = true
    function Card() {
      const ref = React.useRef(null)
      signals.useCardSignals(ref, { eventId: 9, surface: 'deck', position: 0 })
      return React.createElement('div', { ref })
    }
    const host = appRoot()
    const root = createRoot(host)
    await React.act(async () => root.render(React.createElement(Card)))
    FakeObserver.show(host.firstChild)
    await vi.advanceTimersByTimeAsync(1_000)
    await openDialog()
    await vi.advanceTimersByTimeAsync(8_000)
    await closeDialog()
    FakeObserver.hide(host.firstChild)
    signals.flush()
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(1_000)
    await React.act(async () => root.unmount())
  })
})
