// Mid-session retuning: the server's fresh ranking may rearrange only what the user
// has not reached or touched, the boundary is found by event id (never by an index into
// the deck, which hides decided cards), the refilled slots carry the server's fresh copy
// of each card, and a stale response must never apply.
import { describe, expect, it } from 'vitest'
import { createLatest, retuneClock, retuneTail } from './retune.js'

const ev = (id, extra = {}) => ({ id, ...extra })
const ids = (list) => list.map((e) => e.id)

describe('retuneTail', () => {
  const none = new Set()

  it('reorders the unseen tail to the server order and leaves the head alone', () => {
    const list = [ev(1), ev(2), ev(3), ev(4), ev(5)]
    const server = [ev(5), ev(4), ev(3), ev(2), ev(1)]
    const { order, changed } = retuneTail(list, server, 2, none)
    expect(changed).toBe(true)
    expect(ids(order)).toEqual([1, 2, 5, 4, 3]) // head 1,2 untouched; tail by server rank
  })

  it('acted events keep their exact slots', () => {
    const list = [ev(1), ev(2), ev(3), ev(4), ev(5)]
    const server = [ev(5), ev(4), ev(3), ev(2), ev(1)]
    const { order } = retuneTail(list, server, 2, new Set([4]))
    expect(ids(order)).toEqual([1, 2, 5, 4, 3]) // 4 pinned in place; 3 and 5 swap around it
  })

  it('events the server no longer returns keep their slots', () => {
    const list = [ev(1), ev(2), ev(3), ev(4)]
    const server = [ev(4), ev(2)] // 3 vanished (say, newly disliked elsewhere)
    const { order } = retuneTail(list, server, 0, none)
    expect(ids(order)).toEqual([1, 4, 3, 2])
  })

  it('caller-pinned entries (multi-day) keep their slots', () => {
    const list = [ev(1), ev(2, { span: true }), ev(3), ev(4)]
    const server = [ev(4), ev(3), ev(2, { span: true }), ev(1)]
    const { order } = retuneTail(list, server, 1, none, (e) => e.span)
    expect(ids(order)).toEqual([1, 2, 4, 3])
  })

  it('reports no change when the order already matches, so no cue shows', () => {
    const list = [ev(1), ev(2), ev(3)]
    const { changed, order } = retuneTail(list, list, 0, none)
    expect(changed).toBe(false)
    expect(ids(order)).toEqual([1, 2, 3])
  })

  it('a vanished active card makes the whole list the tail', () => {
    const list = [ev(1), ev(2), ev(3)]
    const server = [ev(3), ev(1), ev(2)]
    const { order } = retuneTail(list, server, 999, none)
    expect(ids(order)).toEqual([3, 1, 2])
  })

  it('dismissed cards stay where the undo overlay is showing them', () => {
    const list = [ev(1), ev(2, { dismissed: true }), ev(3)]
    const server = [ev(3), ev(1)]
    const { order } = retuneTail(list, server, 1, none)
    expect(ids(order)).toEqual([1, 2, 3])
  })

  it('finds the card in view by id when decided cards the deck hides sit before it', () => {
    // The page's list holds cards the deck hides (2 and 4 decided before this visit), so
    // the deck's third card (5) is the list's fifth. Boundary by index into the list
    // would have taken 3 for the card in view and let 5 and the cards before it move.
    const list = [ev(1), ev(2, { liked: true }), ev(3), ev(4, { rsvp_status: 'going' }), ev(5), ev(6), ev(7), ev(8)]
    const deck = list.filter((e) => !e.liked && !e.rsvp_status) // what the deck shows (Discover.jsx hideDecided)
    expect(ids(deck)).toEqual([1, 3, 5, 6, 7, 8])
    const inView = deck[2].id
    const server = [ev(8), ev(7), ev(6), ev(5), ev(4), ev(3), ev(2), ev(1)]
    const { order, changed } = retuneTail(list, server, inView, new Set([3]))
    expect(changed).toBe(true)
    expect(ids(order)).toEqual([1, 2, 3, 4, 5, 8, 7, 6]) // everything up to the card in view stays put
    expect(order[4]).toBe(list[4])
  })

  it('swaps in the server\'s fresh copy of each refilled card, and keeps every other object as it was', () => {
    const list = [
      ev(1, { reasons: ['old'] }), ev(2, { reasons: ['old'] }), ev(3, { reasons: ['old'], going_count: 1 }),
      ev(4, { reasons: ['old'] }), ev(5, { reasons: ['old'], dismissed: true }),
    ]
    const server = [
      ev(4, { reasons: ['new'] }), ev(3, { reasons: ['new'], going_count: 7, friends_going: [{ username: 'maya' }] }),
      ev(1, { reasons: ['new'] }), ev(2, { reasons: ['new'] }), ev(5, { reasons: ['new'] }),
    ]
    const { order, changed } = retuneTail(list, server, 1, new Set([2]))
    expect(changed).toBe(true)
    expect(ids(order)).toEqual([1, 2, 4, 3, 5])
    expect(order[0]).toBe(list[0]) // the head: seen, untouched
    expect(order[1]).toBe(list[1]) // acted: pinned, as it was
    expect(order[2]).toBe(server[0]) // refilled: the server's copy, with its new reasons
    expect(order[3]).toEqual({ id: 3, reasons: ['new'], going_count: 7, friends_going: [{ username: 'maya' }] })
    expect(order[4]).toBe(list[4]) // under its undo overlay
  })

  it('refreshes the cards ahead even when the order stays, without calling it a change', () => {
    const list = [ev(1), ev(2, { going_count: 0 }), ev(3)]
    const server = [ev(1), ev(2, { going_count: 4 }), ev(3)]
    const { order, changed } = retuneTail(list, server, 1, none)
    expect(changed).toBe(false) // no "tuned" cue: nothing moved
    expect(order[0]).toBe(list[0])
    expect(order[1]).toBe(server[1])
  })
})

describe('createLatest', () => {
  it('drops a response that resolves after a newer request began', () => {
    const latest = createLatest()
    const slow = latest.begin()
    const fast = latest.begin()
    expect(latest.isCurrent(slow)).toBe(false)
    expect(latest.isCurrent(fast)).toBe(true)
  })
})

describe('retuneClock', () => {
  it('retunes after a pause, and through a steady run every few decisions or seconds', () => {
    const clock = retuneClock({ quietMs: 2000, maxWaitMs: 5000, everyDecisions: 3 })
    // One decision, then a pause: two seconds later.
    expect(clock.decided(0)).toBe(2000)
    clock.fired()
    // A decision every 1.8 s never pauses for two: the third one retunes at once.
    expect(clock.decided(10_000)).toBe(2000)
    expect(clock.decided(11_800)).toBe(2000)
    expect(clock.decided(13_600)).toBe(0)
    clock.fired()
    // Slow but steady (every 1.9 s) with the count reset by a fire: never later than
    // five seconds after the first decision of the run.
    expect(clock.decided(20_000)).toBe(2000)
    clock.fired()
    expect(clock.decided(30_000)).toBe(2000)
    expect(clock.decided(34_000)).toBe(1000) // 30 s + 5 s is the latest
  })
})
