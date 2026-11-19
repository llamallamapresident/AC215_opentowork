// One truth about decisions across surfaces (eventBus.js) and its two seams:
// decisions.js publishes every decision once its calls succeed, and useEventList.js
// applies it to every list, on screen or remembered. A decision made in the picks over
// the deck shows on the deck, and in Catalog the next time it opens.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'

vi.mock('./api.js', () => ({
  default: {
    getFeed: vi.fn(),
    setRsvp: vi.fn(() => Promise.resolve(null)),
    deleteRsvp: vi.fn(() => Promise.resolve(null)),
    recordInteraction: vi.fn(() => Promise.resolve(null)),
  },
  USE_MOCK: false,
}))

import api from './api.js'
import { saveSession } from './auth.js'
import {
  applyEventChange, loadWithChanges, mergeEventChange, publishEventChange, subscribeEventChanges,
} from './eventBus.js'
import {
  mightGo, mustGo, notForMe, removeFromList, toggleInterest, undoMightGo, undoMustGo, undoNotForMe,
} from './decisions.js'
import { loadFeed, useEventList } from './useEventList.js'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

// A feed card: decision fields plus what only the feed knows (its score, match, reasons).
const card = (id, extra = {}) => ({
  id,
  title: `Event ${id}`,
  rsvp_status: 'none',
  liked: false,
  score: 1.25,
  match: 'good',
  reasons: [{ kind: 'for-you', label: 'You like talks' }],
  ...extra,
})

// A promise to resolve by hand, for a load still in flight.
function deferred() {
  let resolve
  const promise = new Promise((r) => {
    resolve = r
  })
  return { promise, resolve }
}

// Each test signs in as its own account, so the lists useEventList remembers (per
// token) never leak from one test into the next.
let account = 0
beforeEach(() => {
  account += 1
  localStorage.clear()
  saveSession({ token: `token-${account}`, email: `user${account}@college.edu` })
  vi.clearAllMocks()
})

function Probe({ listKey, load, onRender }) {
  onRender(useEventList(listKey, load))
  return null
}

/** Render useEventList(key, load); `seen.current` is its latest result. */
async function mount(listKey, load) {
  const root = createRoot(document.createElement('div'))
  const seen = { current: null }
  await act(async () => {
    root.render(createElement(Probe, { listKey, load, onRender: (result) => (seen.current = result) }))
  })
  return { seen, unmount: () => act(() => root.unmount()) }
}

const never = () => new Promise(() => {}) // a load that has not answered yet

describe('the bus', () => {
  it('tells every subscriber until it unsubscribes, and one broken listener stops nobody', () => {
    const heard = []
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => {})
    const stopBroken = subscribeEventChanges(() => {
      throw new Error('broken list')
    })
    const stop = subscribeEventChanges((change) => heard.push(change.id))
    publishEventChange({ id: 1, rsvp_status: 'going' })
    stop()
    publishEventChange({ id: 2, rsvp_status: 'going' })
    stopBroken()
    expect(heard).toEqual([1])
    expect(quiet).toHaveBeenCalledTimes(2)
    quiet.mockRestore()
  })

  it('ignores a change without an id', () => {
    const heard = vi.fn()
    const stop = subscribeEventChanges(heard)
    publishEventChange(null)
    publishEventChange({ rsvp_status: 'going' })
    stop()
    expect(heard).not.toHaveBeenCalled()
  })

  it('moves only the decision fields, keeping what each list knows itself', () => {
    const list = [card(1), card(2)]
    // A plan card from Social: no score, no match, its own reasons.
    const plan = { ...card(1, { rsvp_status: 'going', liked: true }), score: null, match: null, reasons: [] }
    const next = applyEventChange(list, plan)
    expect(next).not.toBe(list)
    expect(next[0]).toMatchObject({ rsvp_status: 'going', liked: true, score: 1.25, match: 'good' })
    expect(next[0].reasons).toEqual(list[0].reasons)
    expect(next[1]).toBe(list[1]) // the others are the same objects
    expect(list[0].rsvp_status).toBe('none') // never mutated in place
  })

  it('returns the same list when nothing changes, so it is not re-rendered', () => {
    const list = [card(1, { rsvp_status: 'going', liked: true })]
    expect(applyEventChange(list, { id: 1, rsvp_status: 'going', liked: true })).toBe(list)
    expect(applyEventChange(list, { id: 9, rsvp_status: 'going' })).toBe(list) // not in this list
    expect(applyEventChange(null, { id: 1, liked: true })).toBeNull() // a list still loading
    // Not for me's memory is a fresh object each time: equal fields are the same state.
    const dismissed = [card(1, { dismissed: { rsvp_status: 'none', liked: false } })]
    expect(applyEventChange(dismissed, { id: 1, dismissed: { rsvp_status: 'none', liked: false } })).toBe(dismissed)
    // A field the change does not carry stays as it was.
    expect(mergeEventChange(card(1, { liked: true }), { id: 1, rsvp_status: 'going' })).toMatchObject({ liked: true })
  })

  it('drops an event that is removed, and clears Not for me on undo', () => {
    const list = [card(1), card(2, { dismissed: { rsvp_status: 'going', liked: true } })]
    expect(applyEventChange(list, { id: 1, removed: true }).map((e) => e.id)).toEqual([2])
    const undone = applyEventChange(list, { id: 2, rsvp_status: 'going', liked: true, dismissed: null })
    expect(undone[1]).toMatchObject({ rsvp_status: 'going', liked: true, dismissed: null })
  })

  it('applies to a load what was decided while it was out', async () => {
    const response = deferred()
    const loading = loadWithChanges(() => response.promise)
    publishEventChange({ id: 2, rsvp_status: 'going', liked: true })
    response.resolve([card(1), card(2)]) // written by the server before the RSVP
    const list = await loading
    expect(list[1]).toMatchObject({ rsvp_status: 'going', liked: true })
    // Once it has answered it stops listening.
    publishEventChange({ id: 1, liked: true })
    expect(list[0].liked).toBe(false)
  })
})

describe('decisions publish what they return', () => {
  function listen() {
    const heard = []
    const stop = subscribeEventChanges((change) => heard.push(change))
    return { heard, stop }
  }

  it("I'll go, Maybe and their undos", async () => {
    const { heard, stop } = listen()
    const going = await mustGo(card(1))
    expect(heard).toEqual([going])
    expect(going).toMatchObject({ rsvp_status: 'going', liked: true })
    expect(await undoMustGo(going)).toBe(heard[1])
    expect(heard[1].rsvp_status).toBe('none')
    const maybe = await mightGo(card(2))
    expect(heard[2]).toBe(maybe)
    expect(maybe).toMatchObject({ rsvp_status: 'interested', liked: true })
    expect(await undoMightGo(maybe)).toMatchObject({ rsvp_status: 'none' })
    expect(heard).toHaveLength(4)
    stop()
  })

  it('the heart, Not for me and its undo', async () => {
    const { heard, stop } = listen()
    const liked = await toggleInterest(card(1))
    expect(heard[0]).toBe(liked)
    expect(liked.liked).toBe(true)
    const hidden = await notForMe(card(2, { rsvp_status: 'going', liked: true }))
    expect(heard[1]).toBe(hidden)
    expect(hidden.dismissed).toEqual({ rsvp_status: 'going', liked: true })
    const back = await undoNotForMe(hidden)
    expect(heard[2]).toBe(back)
    expect(back).toMatchObject({ rsvp_status: 'going', liked: true, dismissed: null })
    stop()
  })

  it('removing from the plans tells other lists the RSVP is gone, and the caller to drop it', async () => {
    const { heard, stop } = listen()
    expect(await removeFromList(card(1, { rsvp_status: 'interested', liked: true }))).toBeNull()
    expect(heard).toEqual([expect.objectContaining({ id: 1, rsvp_status: 'none', liked: true })])
    stop()
  })

  it('publishes nothing when the call fails', async () => {
    const { heard, stop } = listen()
    api.setRsvp.mockRejectedValueOnce(new Error('offline'))
    await expect(mustGo(card(1))).rejects.toThrow('offline')
    api.recordInteraction.mockRejectedValueOnce(new Error('offline'))
    await expect(toggleInterest(card(1))).rejects.toThrow('offline')
    expect(heard).toEqual([])
    stop()
  })
})

describe('every list follows the decisions', () => {
  it('a published going event updates a remembered list', async () => {
    const first = await mount('feed', () => Promise.resolve([card(1), card(2)]))
    await first.unmount() // the user goes to Social; the feed is only remembered now

    publishEventChange({ ...card(2), rsvp_status: 'going', liked: true, score: null, match: null })

    const back = await mount('feed', never) // the next visit shows the remembered list at once
    expect(back.seen.current.events[1]).toMatchObject({ rsvp_status: 'going', liked: true, score: 1.25, match: 'good' })
    await back.unmount()
  })

  it('the list on screen follows a decision made over it', async () => {
    const deck = await mount('feed', () => Promise.resolve([card(1), card(2)]))
    // "I'll go" in the daily picks, over the deck.
    await act(async () => {
      await mustGo(card(1))
    })
    expect(deck.seen.current.events[0]).toMatchObject({ rsvp_status: 'going', liked: true, match: 'good' })
    expect(deck.seen.current.events[1]).toEqual(card(2))
    await deck.unmount()
  })

  it('keeps a decision made while the first load was out', async () => {
    const response = deferred()
    const page = await mount('feed', () => response.promise)
    expect(page.seen.current.events).toBeNull()
    await act(async () => {
      publishEventChange({ ...card(1), rsvp_status: 'going', liked: true })
      response.resolve([card(1), card(2)]) // the server answered from before the RSVP
    })
    expect(page.seen.current.events[0]).toMatchObject({ rsvp_status: 'going', liked: true })
    await page.unmount()
  })

  it('Not for me elsewhere leaves a remembered list by the next visit', async () => {
    const first = await mount('feed', () => Promise.resolve([card(1), card(2)]))
    await first.unmount()
    await notForMe(card(1))
    const second = await mount('feed', never)
    expect(second.seen.current.events.map((e) => e.id)).toEqual([2])
    await second.unmount()
  })

  it('an undo before the next visit puts it back', async () => {
    const first = await mount('feed', () => Promise.resolve([card(1), card(2)]))
    await first.unmount()
    // "Hidden · Undo" in the daily picks, pressed within its few seconds.
    await undoNotForMe(await notForMe(card(1)))
    const second = await mount('feed', never)
    expect(second.seen.current.events.map((e) => e.id)).toEqual([1, 2])
    expect(second.seen.current.events[0]).toMatchObject({ rsvp_status: 'none', liked: false, dismissed: null })
    await second.unmount()
  })

  it("leaves another account's lists alone", async () => {
    const mine = await mount('feed', () => Promise.resolve([card(1)]))
    await mine.unmount()
    const me = localStorage.getItem('yardbird.token')
    saveSession({ token: `${me}-other`, email: 'other@college.edu' })
    publishEventChange({ id: 1, rsvp_status: 'going', liked: true })
    saveSession({ token: me, email: 'me@college.edu' })
    const again = await mount('feed', never)
    expect(again.seen.current.events[0].rsvp_status).toBe('none')
    await again.unmount()
  })

  it('keeps its shape: events, error, refreshFailed, retrying, reload, replaceEvent, setList', async () => {
    const page = await mount('feed', () => Promise.resolve([card(1), card(2)]))
    expect(Object.keys(page.seen.current).sort()).toEqual(['error', 'events', 'refreshFailed', 'reload', 'replaceEvent', 'retrying', 'setList'])
    await act(async () => page.seen.current.replaceEvent(1, card(1, { liked: true })))
    expect(page.seen.current.events[0].liked).toBe(true)
    await act(async () => page.seen.current.setList((list) => [...list].reverse()))
    expect(page.seen.current.events.map((e) => e.id)).toEqual([2, 1])
    await page.unmount()
  })
})

describe('a refresh that fails over a remembered list', () => {
  it('keeps the list, says so (refreshFailed), and reload() loads again', async () => {
    const first = await mount('feed', () => Promise.resolve([card(1), card(2)]))
    await first.unmount()
    let fail = true
    const load = () => (fail ? Promise.reject(new Error('down')) : Promise.resolve([card(3)]))
    const again = await mount('feed', load)
    expect(again.seen.current.events.map((e) => e.id)).toEqual([1, 2])
    expect(again.seen.current.refreshFailed).toBe(true)
    fail = false
    await act(async () => again.seen.current.reload())
    expect(again.seen.current.refreshFailed).toBe(false)
    expect(again.seen.current.retrying).toBe(false)
    expect(again.seen.current.events.map((e) => e.id)).toEqual([3])
    await again.unmount()
  })

  it('is not a refresh failure when nothing was loaded before', async () => {
    const page = await mount('fresh-list', () => Promise.reject(new Error('down')))
    expect(page.seen.current.events).toBe(null)
    expect(page.seen.current.error).toBe('down')
    expect(page.seen.current.refreshFailed).toBe(false)
    await page.unmount()
  })
})

describe('loadFeed', () => {
  it("resolves to the feed's events, an array, with decisions made meanwhile", async () => {
    const response = deferred()
    api.getFeed.mockReturnValueOnce(response.promise)
    const loading = loadFeed()
    publishEventChange({ id: 2, liked: true })
    response.resolve({ events: [card(1), card(2)], next_cursor: null, personalized: true })
    const events = await loading
    expect(Array.isArray(events)).toBe(true)
    expect(events.map((e) => [e.id, e.liked])).toEqual([[1, false], [2, true]])
    expect(api.getFeed).toHaveBeenCalledTimes(1)
  })
})
