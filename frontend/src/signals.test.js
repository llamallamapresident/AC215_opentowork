// The implicit-signal pipeline: the dwell clock's honesty rules (pauses, the cap),
// the queue's batching and coalescing, and the tracker's idle and tab-hide behavior.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearSession, saveSession } from './auth.js'

vi.mock('./api.js', () => ({
  default: { postSignals: vi.fn(() => Promise.resolve(null)) },
  USE_MOCK: false,
}))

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
    signals.recordSignal({ event_id: 1, kind: 'impression', surface: 'discover', position: 0 })
    signals.recordSignal({ event_id: 2, kind: 'detail', surface: 'panel' })
    expect(api.postSignals).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(signals.FLUSH_MS)
    expect(api.postSignals).toHaveBeenCalledTimes(1)
    expect(api.postSignals.mock.calls[0][0]).toHaveLength(2)
  })

  it('coalesces dwell rows for the same card and surface', () => {
    const merged = signals.coalesce([
      { event_id: 1, kind: 'dwell', ms: 1000, surface: 'flit', position: 0 },
      { event_id: 1, kind: 'impression', surface: 'flit', position: 0 },
      { event_id: 1, kind: 'dwell', ms: 500, surface: 'flit', position: 1 },
      { event_id: 1, kind: 'dwell', ms: 200, surface: 'discover', position: 2 },
    ])
    const dwells = merged.filter((s) => s.kind === 'dwell')
    expect(dwells).toHaveLength(2) // flit summed, discover separate
    expect(dwells.find((s) => s.surface === 'flit')).toMatchObject({ ms: 1500, position: 1 })
    expect(merged.filter((s) => s.kind === 'impression')).toHaveLength(1)
  })

  it('drops signals when signed out', async () => {
    clearSession()
    signals.recordSignal({ event_id: 1, kind: 'impression', surface: 'discover' })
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
      surface: 'flit',
      position: 3,
      onExit: (ms) => exits.push(ms),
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
    expect(dwell).toMatchObject({ event_id: 7, surface: 'flit', position: 3 })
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
    expect(exits).toEqual([4_000]) // the surface heard about the exit too
    Object.defineProperty(document, 'hidden', { value: false, configurable: true })
  })

  it('unwatch reports the remaining dwell', async () => {
    const { el, unwatch } = card()
    FakeObserver.show(el)
    await vi.advanceTimersByTimeAsync(1_500)
    unwatch()
    signals.flush()
    expect(posted().find((s) => s.kind === 'dwell').ms).toBe(1_500)
  })
})
