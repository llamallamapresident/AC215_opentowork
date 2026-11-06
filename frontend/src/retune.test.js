// Mid-session retuning: the server's fresh ranking may rearrange only what the user
// has not reached or touched, and a stale response must never apply. Plus the badge
// chain that guarantees every card at least a logo.
import { describe, expect, it } from 'vitest'
import { createLatest, retuneTail } from './retune.js'
import { faviconUrl, settleFavicon, shouldTryFavicon, sourceDomain } from './components/SourceBadge.jsx'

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

describe('the source badge chain', () => {
  it('derives the domain from the event page URL', () => {
    expect(sourceDomain('https://www.harvard.edu/events/1')).toBe('harvard.edu')
    expect(sourceDomain('https://library.harvard.edu/x')).toBe('library.harvard.edu')
    expect(sourceDomain('not a url')).toBeNull()
    expect(faviconUrl('library.harvard.edu')).toContain('library.harvard.edu')
  })

  it('tries the favicon once, then remembers a failure for the whole session', () => {
    const cache = new Map()
    expect(shouldTryFavicon('x.edu', cache, false)).toBe(true)
    settleFavicon('x.edu', false, cache)
    expect(shouldTryFavicon('x.edu', cache, false)).toBe(false) // brand mark from now on
    settleFavicon('y.edu', true, cache)
    expect(shouldTryFavicon('y.edu', cache, false)).toBe(true)
  })

  it('never fetches in mock mode and never without a domain', () => {
    expect(shouldTryFavicon('x.edu', new Map(), true)).toBe(false)
    expect(shouldTryFavicon(null, new Map(), false)).toBe(false)
  })
})
