// The deck (pages/Discover.jsx) and its card art (art.js): the pure helpers (the toast
// after each decision, what the deck hides, the reasons and their marks, the card's
// tags, which keys are the deck's), then the deck itself rendered: ✕ and ♥ both move on
// with a toast, a dialog over the deck keeps its keys, and a card decided elsewhere
// leaves while one decided here stays; then the page: loading, a friendly error with
// a retry, and "More" opening the event panel over the deck.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createElement, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import Discover, {
  DECK_KEYS, Deck, REASON_ICON, REASON_LABEL, TITLE_SIZES, TOAST_MS, deckKeyAction, deckTags, fitTitleSize, hideDecided,
  isDecided, isPass, oneCopyEach, reasonIcon, reasonLabel, sheetShouldClose, toastAfter, toggleExpanded, whyDots, whyGroups,
  whyHeadline, whyHeadlineKind, whyLines,
} from './pages/Discover.jsx'
import Modal from './components/Modal.jsx'
import { ClockIcon, PeopleIcon, SparkleIcon, UserIcon } from './components/icons.jsx'
import { artCategory, artDate, artTileHtml, artVars, hashSeed } from './art.js'
import * as decisions from './decisions.js'

// The decisions answer at once with the event as it should now look, as decisions.js
// does after its calls succeed; the rendered deck is what is under test.
vi.mock('./decisions.js', () => ({
  mustGo: vi.fn(async (e) => ({ ...e, rsvp_status: 'going', liked: true })),
  notForMe: vi.fn(async (e) => ({
    ...e, rsvp_status: 'none', liked: false, dismissed: { rsvp_status: e.rsvp_status, liked: Boolean(e.liked) },
  })),
  toggleInterest: vi.fn(async (e) => ({ ...e, liked: !e.liked })),
  undoNotForMe: vi.fn(async (e) => ({ ...e, ...e.dismissed, dismissed: null })),
}))

// The page's list, as useEventList would hand it over: `initial` and `error` as the test
// sets them, `load` what loadFeed answers.
const feed = vi.hoisted(() => ({ initial: null, error: null, load: null }))
vi.mock('./useEventList.js', async () => {
  const { useState } = await import('react')
  return {
    loadFeed: () => feed.load(),
    useEventList: () => {
      const [events, setEvents] = useState(feed.initial)
      return {
        events,
        error: feed.error,
        replaceEvent: (id, next) => setEvents((list) => list.map((e) => (e.id === id ? next : e))),
        setList: setEvents,
      }
    },
  }
})

describe('the details sheet', () => {
  it('the chevron is a toggle: open, then close', () => {
    expect(toggleExpanded(null, 7)).toBe(7)
    expect(toggleExpanded(7, 7)).toBeNull()
  })

  it('opening another card moves the sheet there', () => {
    expect(toggleExpanded(7, 9)).toBe(9)
  })

  it('a downward drag closes it only from the top of its scroll', () => {
    expect(sheetShouldClose(120, true)).toBe(true)
    expect(sheetShouldClose(120, false)).toBe(false) // mid-scroll: that drag was reading
    expect(sheetShouldClose(30, true)).toBe(false) // a wobble, not a dismissal
    expect(sheetShouldClose(-90, true)).toBe(false) // upward: never
  })
})

describe('the toast after a decision', () => {
  it('a heart offers I\'ll go, I\'ll go confirms, Not for me offers Undo', () => {
    let toast = toastAfter(null, { type: 'liked', id: 3 })
    expect(toast).toEqual({ id: 3, kind: 'liked' })
    toast = toastAfter(toast, { type: 'going', id: 3 })
    expect(toast).toEqual({ id: 3, kind: 'going' })
    expect(toastAfter(toast, { type: 'dismissed', id: 4 })).toEqual({ id: 4, kind: 'dismissed' }) // the newest wins
    expect(toastAfter(toast, { type: 'close' })).toBeNull()
  })

  it('taking the decision back clears its toast, and only its toast', () => {
    const toast = { id: 3, kind: 'liked' }
    expect(toastAfter(toast, { type: 'left', id: 3 })).toBeNull()
    expect(toastAfter(toast, { type: 'left', id: 8 })).toBe(toast)
    expect(toastAfter(null, { type: 'left', id: 8 })).toBeNull()
  })

  it('ignores anything it does not know, and every kind times out', () => {
    const toast = { id: 3, kind: 'liked' }
    expect(toastAfter(toast, { type: 'scrolled' })).toBe(toast)
    for (const kind of ['liked', 'going', 'dismissed']) expect(TOAST_MS[kind]).toBeGreaterThanOrEqual(4000)
  })
})

describe('the event art (art.js)', () => {
  const event = { id: 42, title: 'Jazz at the Yard', category: 'arts', start_time: '2026-11-21T19:00:00-05:00', end_time: '2026-11-21T21:00:00-05:00' }

  it('is deterministic per event, and differs between events', () => {
    expect(artVars(event)).toEqual(artVars({ ...event }))
    expect(hashSeed('42:Jazz at the Yard')).toBe(hashSeed('42:Jazz at the Yard'))
    expect(artVars(event)).not.toEqual(artVars({ ...event, id: 43 }))
  })

  it('draws an unknown or missing category as other', () => {
    expect(artCategory(event)).toBe('arts')
    expect(artCategory({ category: 'mystery' })).toBe('other')
    expect(artCategory({})).toBe('other')
  })

  it('writes the poster date: day, weekday and month, time', () => {
    const date = artDate(event, new Date('2026-11-18T12:00:00-05:00'))
    expect(date.day).toBe(String(new Date(event.start_time).getDate()))
    expect(date.top).toContain(' · ')
    expect(date.time).toMatch(/\d/)
  })

  it('says when an exhibition under way closes', () => {
    const show = { ...event, start_time: '2026-11-01T10:00:00-04:00', end_time: '2026-12-20T17:00:00-05:00' }
    const date = artDate(show, new Date('2026-11-18T12:00:00-05:00'))
    expect(date.top.startsWith('Until')).toBe(true)
    expect(date.day).toBe(String(new Date('2026-12-20T17:00:00-05:00').getDate()))
    expect(date.time).toBe('On now')
  })

  it('makes a popup tile with the icon, and the photo when there is one, escaped', () => {
    const bare = artTileHtml(event, { title: 'Arts & Culture' })
    expect(bare).toContain('art-arts')
    expect(bare).toContain('<svg')
    expect(bare).toContain('title="Arts &amp; Culture"')
    expect(bare).not.toContain('<img')
    expect(artTileHtml({ ...event, image_url: 'https://x.org/a.jpg?"><b>' })).toContain('src="https://x.org/a.jpg?&quot;&gt;&lt;b&gt;"')
  })
})

describe('what the deck shows', () => {
  const cards = [
    { id: 1, liked: false, rsvp_status: 'none' },
    { id: 2, liked: true, rsvp_status: 'none' },
    { id: 3, liked: false, rsvp_status: 'going' },
    { id: 4, liked: false, rsvp_status: 'interested' },
    { id: 5 },
    { id: 6, liked: false, rsvp_status: 'none', dismissed: { rsvp_status: 'none', liked: false } },
  ]

  it('hides cards the user has already decided on, Not for me included', () => {
    expect(hideDecided(cards, new Set()).map((c) => c.id)).toEqual([1, 5])
    expect(cards.map(isDecided)).toEqual([false, true, true, true, false, true])
  })

  it('keeps a card decided during this visit, so nothing vanishes under the thumb', () => {
    expect(hideDecided(cards, new Set([2, 3, 6])).map((c) => c.id)).toEqual([1, 2, 3, 5, 6])
  })

  it('asks once about an event two sources list: the same title at the same minute', () => {
    const film = { title: 'Ashes and Diamonds', start_time: '2026-11-22T00:00:00+00:00' }
    const list = [
      { id: 319, ...film },
      { id: 120, title: 'Kanał', start_time: '2026-11-23T00:00:00+00:00' },
      { id: 608, ...film, title: 'ashes and diamonds ', start_time: '2026-11-22T00:00:00Z' }, // the other source's copy
      { id: 700, ...film, start_time: '2026-11-29T00:00:00+00:00' }, // another showing: its own card
    ]
    expect(oneCopyEach(list).map((e) => e.id)).toEqual([319, 120, 700])
  })
})

describe('why a card is here', () => {
  it('names every reason kind, and nothing else', () => {
    expect(reasonLabel('for-you')).toBe('For you')
    expect(reasonLabel('people-like-you')).toBe('People like you')
    expect(reasonLabel('popular')).toBe('Popular')
    expect(reasonLabel('held-back')).toBe('Held back')
    expect(reasonLabel('soon')).toBe('Soon')
    expect(reasonLabel('explore')).toBe('Worth a look')
    expect(reasonLabel('profile')).toBe('Your profile')
    expect(reasonLabel('friends')).toBe('Friends are going')
    expect(reasonLabel('ai')).toBe('Picked for you')
    expect(Object.keys(REASON_LABEL).sort()).toEqual(
      ['ai', 'explore', 'for-you', 'friends', 'held-back', 'people-like-you', 'popular', 'profile', 'soon'],
    ) // the contract's enum (openapi CardReason.kind)
    expect(reasonLabel(null)).toBeNull()
    expect(reasonLabel('nearby')).toBeNull() // a reason the backend may add later: no mark, no error
  })

  it('marks each kind with who or what it comes from', () => {
    expect(reasonIcon('profile')).toBe(UserIcon)
    expect(reasonIcon('friends')).toBe(PeopleIcon)
    expect(reasonIcon('ai')).toBe(SparkleIcon)
    expect(reasonIcon('soon')).toBe(ClockIcon)
    expect(reasonIcon('held-back')).toBeNull() // its minus sign says it
    expect(reasonIcon('nearby')).toBeNull()
    expect(Object.keys(REASON_ICON).every((kind) => kind in REASON_LABEL)).toBe(true)
  })

  const scored = {
    reason: 'for-you',
    reasons: [
      { kind: 'for-you', label: 'You like Harvard Kennedy School events', summary: 'You like Harvard Kennedy School events',
        detail: 'From your hearts and saves.', tags: ['source:harvard_hks'], weight: 0.62 },
      { kind: 'soon', label: 'Starts in 2 days', summary: 'Starts in 2 days', detail: 'Sooner events rank a little higher.', weight: 0.15 },
      { kind: 'held-back', label: 'You often pass on evening events', summary: 'You often pass on evening events',
        detail: 'From the cards like this you passed on.', tags: ['evening'], weight: -0.31 },
    ],
  }

  it('the box lists the terms of the score with their weights and where they come from, tags left out', () => {
    expect(whyLines(scored)).toEqual([
      { kind: 'for-you', label: 'You like Harvard Kennedy School events', detail: 'From your hearts and saves.', weight: 0.62 },
      { kind: 'soon', label: 'Starts in 2 days', detail: 'Sooner events rank a little higher.', weight: 0.15 },
      { kind: 'held-back', label: 'You often pass on evening events', detail: 'From the cards like this you passed on.', weight: -0.31 },
    ])
  })

  it('reads the profile and friends terms like any other, a "less of" pick as a term that holds back', () => {
    const card = {
      reason: 'friends',
      reasons: [
        { kind: 'friends', label: 'maya and 2 friends are going', summary: 'maya and 2 friends are going',
          detail: "Friends see each other's Going.", weight: 0.3, count: 3 },
        { kind: 'profile', label: 'You picked Arts & Culture', summary: 'You picked Arts & Culture', detail: 'From your profile', weight: 0.21 },
        { kind: 'profile', label: 'You asked for fewer career fair events', summary: 'You asked for fewer career fair events',
          detail: 'From your profile', weight: -0.4 },
      ],
    }
    const { pulling, holding, max } = whyGroups(whyLines(card))
    expect(pulling.map((l) => l.label)).toEqual(['maya and 2 friends are going', 'You picked Arts & Culture'])
    expect(holding).toEqual([
      { kind: 'profile', label: 'You asked for fewer career fair events', detail: 'From your profile', weight: -0.4 },
    ])
    expect(max).toBe(0.4)
    expect(whyHeadline(card)).toBe('maya and 2 friends are going')
    expect(whyHeadlineKind(card)).toBe('friends')
    // The card already shows its friends going: the footnote names the next reason...
    expect(whyHeadline(card, ['friends'])).toBe('You picked Arts & Culture')
    expect(whyHeadlineKind(card, ['friends'])).toBe('profile')
    // ...unless friends are the only pull.
    expect(whyHeadline({ reasons: [card.reasons[0], card.reasons[2]] }, ['friends'])).toBe('maya and 2 friends are going')
  })

  it('splits what pulls the card up from what holds it back, measured against the strongest', () => {
    const { pulling, holding, max } = whyGroups(whyLines(scored))
    expect(pulling.map((l) => l.kind)).toEqual(['for-you', 'soon'])
    expect(holding.map((l) => l.kind)).toEqual(['held-back'])
    expect(max).toBe(0.62)
    const moved = whyGroups([{ kind: 'explore', label: 'Something different for you', detail: null, weight: null }])
    expect(moved.pulling).toHaveLength(1)             // the variety pass has no weight, and still shows
    expect(moved.max).toBe(0)
  })

  it('a bare reason still gets one line, and a new kind keeps its own words', () => {
    expect(whyLines({ reason: 'popular' })).toEqual([{ kind: 'popular', label: 'Popular', detail: null, weight: null }])
    expect(whyLines({ reason: null, reasons: [] })).toEqual([])
    expect(whyLines({ reasons: [{ kind: 'nearby', label: 'Near you', detail: null }] }))
      .toEqual([{ kind: 'nearby', label: 'Near you', detail: null, weight: null }])
  })

  it('the footnote is the first term that pulls the card up, in the backend\'s words, with its kind', () => {
    expect(whyHeadline(scored)).toBe('You like Harvard Kennedy School events')
    expect(whyHeadlineKind(scored)).toBe('for-you')
    const heldFirst = { reasons: [scored.reasons[2], scored.reasons[1]] }
    expect(whyHeadline(heldFirst)).toBe('Starts in 2 days')           // never a term that holds it back
    expect(whyHeadlineKind(heldFirst)).toBe('soon')
    expect(whyHeadline({ reasons: [scored.reasons[2]] })).toBeNull()
    expect(whyHeadlineKind({ reasons: [scored.reasons[2]] })).toBeNull()
    expect(whyHeadline({ reasons: [{ kind: 'explore', label: 'Something different for you', weight: null }] }))
      .toBe('Something different for you')
    expect(whyHeadline({ reason: 'popular' })).toBe('Popular')          // an older backend: the label alone
    expect(whyHeadlineKind({ reason: 'popular' })).toBe('popular')
    expect(whyHeadline({ reason: null, reasons: [] })).toBeNull()
  })

  it('the newcomer slot gives way to a profile pick in the footnote; the crowd\'s slot leads', () => {
    const variety = { kind: 'explore', label: 'Something different for you', weight: null }
    const picked = { kind: 'profile', label: 'You picked Film', weight: 0.5 }
    const soon = { kind: 'soon', label: 'Starts in 2 days', weight: 0.15 }
    const food = { kind: 'for-you', label: 'You like events with food', weight: 0.14 }
    expect(whyHeadline({ reasons: [variety, picked, soon] })).toBe('You picked Film') // a film the user picked is not "something different"
    expect(whyHeadlineKind({ reasons: [variety, picked, soon] })).toBe('profile')
    expect(whyHeadline({ reasons: [variety, soon] })).toBe('Something different for you') // nothing of the user's own: the pass says why
    expect(whyHeadline({ reasons: [variety, food, soon] })).toBe('Something different for you') // a small habit is not why it is here
    // "Popular on campus" now means people saved it: it is why the card is here.
    const crowdSlot = { kind: 'popular', label: 'Popular on campus', weight: null, count: 4 }
    const friends = { kind: 'friends', label: 'maya is going', weight: 0.22 }
    expect(whyHeadline({ reasons: [crowdSlot, food, soon] })).toBe('Popular on campus')
    expect(whyHeadlineKind({ reasons: [crowdSlot, food, soon] })).toBe('popular')
    expect(whyHeadline({ reasons: [crowdSlot, picked, soon] })).toBe('Popular on campus')
    expect(whyHeadline({ reasons: [crowdSlot, friends, soon] }, ['friends'])).toBe('Popular on campus') // the card already says maya
  })
})

describe('the why box says where a run of lines comes from once', () => {
  it('keeps a detail only under the last of the lines in a row that share it, group by group', () => {
    const line = (label, detail, weight) => ({ kind: 'for-you', label, detail, weight })
    const OWN = 'From your hearts and saves, and from the cards you lingered on or passed.'
    const PROFILE = 'From your profile'
    const { pulling, holding } = whyGroups([
      line('You like film events', OWN, 0.5),
      line('You like evening events', OWN, 0.3),
      line('You asked for arts & culture events', PROFILE, 0.25),
      line('Starts tomorrow', 'Sooner events rank a little higher.', 0.1),
      line('You asked for fewer career events', PROFILE, -0.4),
      line('You asked for fewer online events', PROFILE, -0.2),
    ])
    expect(pulling.map((l) => l.detail)).toEqual([null, OWN, PROFILE, 'Sooner events rank a little higher.'])
    expect(holding.map((l) => l.detail)).toEqual([null, PROFILE])
    expect(pulling[0].label).toBe('You like film events') // the line itself stays
    // Not a run: the same detail apart keeps both.
    const apart = whyGroups([line('a', OWN, 0.5), line('b', PROFILE, 0.4), line('c', OWN, 0.3)])
    expect(apart.pulling.map((l) => l.detail)).toEqual([OWN, PROFILE, OWN])
  })
})

describe('the why box', () => {
  it('shows a term\'s strength as one to three dots against the strongest, none for variety', () => {
    expect(whyDots(0.62, 0.62)).toBe(3)
    expect(whyDots(0.3, 0.62)).toBe(2)
    expect(whyDots(0.1, 0.62)).toBe(1)
    expect(whyDots(-0.5, 0.62)).toBe(3)       // what holds the card back, by size
    expect(whyDots(null, 0.62)).toBe(0)
    expect(whyDots(0.2, 0)).toBe(0)
  })
})

describe('the card\'s tags', () => {
  it('speak the taxonomy: what the event is, then perks and cost, format, audience, the rest of access', () => {
    const event = {
      subcategories: ['film-screening'],
      general_tags: ['evening', 'registration-required', 'in-person', 'grad-students', 'food-provided', 'free', 'weekend'],
      tags: ['free-food'],
    }
    expect(deckTags(event)).toEqual([
      { key: 'film-screening', label: 'Film' }, // the taxonomy's name for it
      { key: 'food-provided', label: 'Food provided' },
      { key: 'free', label: 'Free' },
      { key: 'grad-students', label: 'Grad students' },
    ])
    expect(deckTags(event, 10).map((t) => t.key)).toEqual(['film-screening', 'food-provided', 'free', 'grad-students', 'registration-required'])
  })

  it('leave out in person and the timing tags, which the date chip already says', () => {
    expect(deckTags({ general_tags: ['in-person', 'evening', 'weekend', 'morning'] })).toEqual([])
    expect(deckTags({ general_tags: ['virtual', 'evening'] })).toEqual([{ key: 'virtual', label: 'Online' }])
    // The where-line says Online already.
    expect(deckTags({ general_tags: ['virtual', 'free'], tags: ['virtual'], location_name: 'Online' }).map((t) => t.key)).toEqual(['free'])
  })

  it('fall back to the extractor\'s tags for an untagged event', () => {
    expect(deckTags({ tags: ['free-food', 'multi-day', 'talk'] })).toEqual([
      { key: 'free-food', label: 'free food' },
      { key: 'talk', label: 'talk' },
    ])
    expect(deckTags({})).toEqual([])
  })
})

describe('the deck\'s keys', () => {
  const key = (k, extra = {}) => ({ key: k, target: document.body, defaultPrevented: false, ...extra })
  let deck
  let outside
  beforeEach(() => {
    deck = document.createElement('div')
    deck.innerHTML = '<button id="heart">♥</button><a id="link" href="/x">x</a><input id="field"><div id="plain"></div><div contenteditable="true" id="note"></div>'
    outside = document.createElement('button')
    document.body.append(deck, outside)
  })
  afterEach(() => {
    deck.remove()
    outside.remove()
  })

  it('maps the arrows, Enter and Escape', () => {
    expect(Object.keys(DECK_KEYS)).toEqual(['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Enter', 'Escape'])
    expect(deckKeyAction(key('ArrowRight'), { within: deck })).toBe('like')
    expect(deckKeyAction(key('ArrowLeft'), { within: deck })).toBe('dislike')
    expect(deckKeyAction(key('ArrowDown'), { within: deck })).toBe('next')
    expect(deckKeyAction(key('Enter'), { within: deck })).toBe('details')
    expect(deckKeyAction(key('a'), { within: deck })).toBeNull()
  })

  it('stands down while a dialog is open over the deck', () => {
    expect(deckKeyAction(key('ArrowRight'), { within: deck, modalOpen: true })).toBeNull()
    expect(deckKeyAction(key('Escape'), { within: deck, modalOpen: true })).toBeNull()
  })

  it('leaves shortcuts, typing and keys someone else took alone', () => {
    for (const mod of ['altKey', 'ctrlKey', 'metaKey', 'shiftKey']) {
      expect(deckKeyAction(key('ArrowRight', { [mod]: true }), { within: deck })).toBeNull()
    }
    expect(deckKeyAction(key('ArrowRight', { defaultPrevented: true }), { within: deck })).toBeNull()
    expect(deckKeyAction(key('ArrowLeft', { target: deck.querySelector('#field') }), { within: deck })).toBeNull()
    expect(deckKeyAction(key('ArrowLeft', { target: deck.querySelector('#note') }), { within: deck })).toBeNull()
  })

  it('lets Enter press a focused button or link; arrows on them still decide', () => {
    expect(deckKeyAction(key('Enter', { target: deck.querySelector('#heart') }), { within: deck })).toBeNull()
    expect(deckKeyAction(key('Enter', { target: deck.querySelector('#link') }), { within: deck })).toBeNull()
    expect(deckKeyAction(key('Enter', { target: deck.querySelector('#plain') }), { within: deck })).toBe('details')
    expect(deckKeyAction(key('ArrowRight', { target: deck.querySelector('#heart') }), { within: deck })).toBe('like')
  })

  it('ignores keys aimed at something outside the deck, such as the top bar', () => {
    expect(deckKeyAction(key('ArrowDown', { target: outside }), { within: deck })).toBeNull()
    expect(deckKeyAction(key('ArrowDown', { target: document.documentElement }), { within: deck })).toBe('next')
  })
})

describe('long titles', () => {
  it('step down to the largest size that fits, never cut', () => {
    expect(fitTitleSize(TITLE_SIZES, (px) => px <= 31)).toBe(31)
    expect(fitTitleSize(TITLE_SIZES, () => true)).toBe(TITLE_SIZES[0])
    expect(fitTitleSize(TITLE_SIZES, () => false)).toBe(TITLE_SIZES[TITLE_SIZES.length - 1])
  })
})

describe('what counts as a pass', () => {
  it('is a quick look and leave, never a long read', () => {
    expect(isPass(400)).toBe(false)    // an accidental flick
    expect(isPass(1500)).toBe(true)    // glanced, moved on
    expect(isPass(4000)).toBe(true)
    expect(isPass(20_000)).toBe(false) // read it: dwell says so, a pass would say the opposite
  })
})

// -- the deck, rendered ---------------------------------------------------------------

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const SLIDE = 700 // each slide's height, which jsdom does not lay out
const wait = (ms) => act(() => new Promise((resolve) => setTimeout(resolve, ms)))
const card = (id, extra = {}) => ({
  id, title: `Event ${id}`, category: 'arts', start_time: '2030-05-01T18:00:00-04:00', end_time: null,
  source_id: 'harvard_seas', liked: false, rsvp_status: 'none', tags: [], reasons: [], friends_going: [], ...extra,
})

describe('the deck, rendered', () => {
  let mounted = []
  let scrolls
  let original

  beforeEach(() => {
    vi.clearAllMocks()
    scrolls = []
    original = Element.prototype.scrollTo
    Element.prototype.scrollTo = function scrollTo(opts) {
      scrolls.push(opts.top / SLIDE)
    }
  })

  afterEach(async () => {
    for (const unmount of mounted) await unmount()
    mounted = []
    Element.prototype.scrollTo = original
  })

  async function renderDeck(initial) {
    const host = document.createElement('div')
    document.body.appendChild(host)
    const root = createRoot(host)
    const page = { acted: new Set() }
    function Page() {
      const [events, setEvents] = useState(initial)
      page.setEvents = setEvents
      page.events = events
      return createElement(Deck, {
        events,
        replaceEvent: (id, next) => setEvents((list) => list.map((e) => (e.id === id ? next : e))),
        acted: page.acted,
        hideDecidedCards: true,
      })
    }
    const router = createMemoryRouter([{ path: '/', element: createElement(Page) }])
    await act(async () => root.render(createElement(RouterProvider, { router })))
    const deckEl = host.querySelector('.deck')
    Object.defineProperty(deckEl, 'clientHeight', { configurable: true, value: SLIDE })
    mounted.push(async () => {
      await act(async () => root.unmount())
      host.remove()
    })
    const titles = () => [...host.querySelectorAll('.deck-title')].map((t) => t.textContent)
    const press = (k, target = document.body) => act(() => {
      target.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }))
    })
    return { host, page, titles, press, deckEl }
  }

  it('♥ by key: the card flies off, the heart is sent, the next card comes up, and the toast offers I\'ll go', async () => {
    const { host, press } = await renderDeck([card(1), card(2), card(3)])
    await press('ArrowRight')
    expect(host.querySelector('.deck-card').className).toContain('deck-leave-right')
    await wait(300)
    expect(decisions.toggleInterest).toHaveBeenCalledWith(expect.objectContaining({ id: 1, liked: false }))
    expect(scrolls).toEqual([1])
    const toast = host.querySelector('.deck2-toast')
    expect(toast.textContent).toContain('Interested')
    expect(toast.textContent).toContain('Event 1') // the card in view is Event 2: the toast says which it is about
    const go = [...toast.querySelectorAll('button')].find((b) => b.textContent.includes("I'll go"))
    await act(async () => go.click())
    expect(decisions.mustGo).toHaveBeenCalledWith(expect.objectContaining({ id: 1, liked: true }))
    expect(host.querySelector('.deck2-toast').textContent).toContain('Going')
    expect(host.querySelector('.deck2-toast a').getAttribute('href')).toBe('/saved')
  })

  it('✕ by button moves on too, and the toast\'s Undo brings the card back into view', async () => {
    const { host } = await renderDeck([card(1), card(2)])
    await act(async () => host.querySelector('[aria-label="Not for me"]').click())
    await wait(300)
    expect(decisions.notForMe).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }))
    expect(scrolls).toEqual([1])
    expect(host.querySelector('.deck-card').className).toContain('deck-card-dismissed') // still in the deck, with its own Undo
    const undo = [...host.querySelectorAll('.deck2-toast button')].find((b) => b.textContent.includes('Undo'))
    await act(async () => undo.click())
    expect(decisions.undoNotForMe).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }))
    expect(scrolls).toEqual([1, 0])
    expect(host.querySelector('.deck2-toast')).toBeNull()
  })

  it('mounts whole cards only around the one in view; the rest keep their slides as art', async () => {
    const { host, titles, deckEl } = await renderDeck(Array.from({ length: 10 }, (_, i) => card(i + 1)))
    expect(titles()).toEqual(['Event 1', 'Event 2', 'Event 3', 'Event 4'])
    expect(host.querySelectorAll('.deck-slide')).toHaveLength(11) // every card's slide, and the end
    expect(host.querySelectorAll('.deck2-placeholder')).toHaveLength(6)
    Object.defineProperty(deckEl, 'scrollTop', { configurable: true, value: 6 * SLIDE })
    await act(async () => deckEl.dispatchEvent(new Event('scroll')))
    expect(titles()).toEqual(['Event 5', 'Event 6', 'Event 7', 'Event 8', 'Event 9', 'Event 10'])
  })

  it('the ♥ of a card already hearted takes the heart back and stays', async () => {
    const { host, page } = await renderDeck([card(1), card(2)])
    page.acted.add(1)
    await act(async () => page.setEvents((list) => list.map((e) => (e.id === 1 ? { ...e, liked: true } : e))))
    await act(async () => host.querySelector('.deck-action-yes').click())
    expect(decisions.toggleInterest).toHaveBeenCalledWith(expect.objectContaining({ id: 1, liked: true }))
    expect(scrolls).toEqual([])
    expect(host.querySelector('.deck-card').className).not.toContain('deck-leave')
  })

  it('a dialog over the deck keeps the arrow keys: nothing is liked or dismissed behind it', async () => {
    const { host, press } = await renderDeck([card(1), card(2)])
    const dialogHost = document.createElement('div')
    document.body.appendChild(dialogHost)
    const dialogRoot = createRoot(dialogHost)
    await act(async () => dialogRoot.render(createElement(Modal, { open: true, onClose: () => {}, label: "Today's picks" },
      createElement('button', { type: 'button', id: 'inside' }, 'Next pick'))))
    const inside = document.getElementById('inside')
    await press('ArrowRight', inside)
    await press('ArrowLeft', inside)
    await press('ArrowDown', inside)
    await press('ArrowRight') // aimed at the page behind: the dialog stops it before the deck
    await wait(300)
    expect(decisions.toggleInterest).not.toHaveBeenCalled()
    expect(decisions.notForMe).not.toHaveBeenCalled()
    expect(scrolls).toEqual([])
    expect(host.querySelector('.deck-card').className).not.toContain('deck-leave')
    await act(async () => dialogRoot.unmount())
    dialogHost.remove()
    await press('ArrowLeft') // the dialog is gone: the deck's keys again
    await wait(300)
    expect(decisions.notForMe).toHaveBeenCalledTimes(1)
  })

  it('a card decided elsewhere leaves the deck; one decided here stays; the card in view stays in view', async () => {
    const { page, titles, deckEl } = await renderDeck([card(1), card(2), card(3), card(4)])
    // The user is on the third card.
    Object.defineProperty(deckEl, 'scrollTop', { configurable: true, value: 2 * SLIDE })
    await act(async () => deckEl.dispatchEvent(new Event('scroll')))
    // The daily picks over the deck: I'll go on the first card, which the deck never touched.
    await act(async () => page.setEvents((list) => list.map((e) => (e.id === 1 ? { ...e, rsvp_status: 'going', liked: true } : e))))
    expect(titles()).toEqual(['Event 2', 'Event 3', 'Event 4'])
    expect(scrolls).toEqual([1]) // Event 3 moved up a slide, and the deck followed it
    // A Not for me made here on the second card: it stays, under its undo overlay.
    page.acted.add(2)
    await act(async () => page.setEvents((list) => list.map((e) => (e.id === 2 ? { ...e, dismissed: { rsvp_status: 'none', liked: false } } : e))))
    expect(titles()).toEqual(['Event 2', 'Event 3', 'Event 4'])
    // Heart elsewhere on a card the deck never touched: gone as well.
    await act(async () => page.setEvents((list) => list.map((e) => (e.id === 4 ? { ...e, liked: true } : e))))
    expect(titles()).toEqual(['Event 2', 'Event 3'])
  })

  it('shows friends going and the category\'s name on the card, and the why box with each term\'s detail', async () => {
    const friendly = card(1, {
      friends_going: [{ id: 2, username: 'maya' }],
      going_count: 12,
      reasons: [
        { kind: 'friends', label: 'maya is going', summary: 'maya is going', detail: 'Friends see each other\'s Going.', weight: 0.22, count: 1 },
        { kind: 'profile', label: 'You picked Arts & Culture', summary: 'You picked Arts & Culture', detail: 'From your profile', weight: 0.2 },
        { kind: 'soon', label: 'Starts tomorrow', summary: 'Starts tomorrow', detail: 'Sooner events rank a little higher.', weight: 0.1 },
      ],
    })
    const { host } = await renderDeck([friendly, card(2, { going_count: 3 })])
    const [first, second] = host.querySelectorAll('.deck-card:not(.deck-end)')
    expect(first.querySelector('.deck-kind').textContent).toBe('Arts & Culture')
    expect(first.querySelector('.deck2-social').textContent).toContain('maya going')
    expect(second.querySelector('.deck2-social').textContent).toContain('3 going') // no friend: the headcount
    const trigger = first.querySelector('.deck-why-trigger')
    expect(trigger.textContent).toBe('You picked Arts & Culture') // the friends line already says maya
    await act(async () => trigger.click())
    const box = first.querySelector('.deck-why')
    expect([...box.querySelectorAll('.deck-why-label')].map((l) => l.textContent.replace(/ \(.*\)$/, ''))).toEqual(
      ['maya is going', 'You picked Arts & Culture', 'Starts tomorrow'],
    )
    expect([...box.querySelectorAll('.deck2-why-detail')].map((d) => d.textContent)).toContain('From your profile')
    expect(box.querySelectorAll('.deck2-why-icon svg')).toHaveLength(3) // friends, profile, soon each have a mark
  })
})

describe('the Discover page', () => {
  let mounted = []
  afterEach(async () => {
    for (const unmount of mounted) await unmount()
    mounted = []
    feed.initial = null
    feed.error = null
    feed.load = null
  })

  async function renderPage(path = '/') {
    const host = document.createElement('div')
    document.body.appendChild(host)
    const root = createRoot(host)
    const router = createMemoryRouter([{ path: '/', element: createElement(Discover) }], { initialEntries: [path] })
    await act(async () => root.render(createElement(RouterProvider, { router })))
    mounted.push(async () => {
      await act(async () => root.unmount())
      host.remove()
    })
    return { host, router }
  }

  it('shows a card-shaped skeleton while the feed loads', async () => {
    const { host } = await renderPage()
    expect(host.querySelector('.deck2-skeleton')).not.toBeNull()
    expect(host.querySelector('[aria-busy="true"]')).not.toBeNull()
  })

  it('a failed load reads as a friendly error with a retry, never the raw message', async () => {
    feed.error = 'Request failed: 502 <html>Bad Gateway</html>'
    const { host } = await renderPage()
    expect(host.textContent).toContain("We couldn't load your feed.")
    expect(host.textContent).not.toContain('Bad Gateway')
    feed.load = () => Promise.reject(new Error('offline'))
    await act(async () => [...host.querySelectorAll('button')].find((b) => b.textContent === 'Try again').click())
    expect(host.textContent).toContain('Still no luck')
    feed.load = () => Promise.resolve([card(1), card(2)])
    await act(async () => [...host.querySelectorAll('button')].find((b) => b.textContent === 'Try again').click())
    expect([...host.querySelectorAll('.deck-title')].map((t) => t.textContent)).toEqual(['Event 1', 'Event 2'])
  })

  it('"More" opens the full event panel over the deck, from ?event= so Back closes it', async () => {
    feed.initial = [card(1, { description: 'Jazz on the lawn.' }), card(2)]
    const { host, router } = await renderPage()
    await act(async () => host.querySelector('[aria-label="Show details"]').click())
    await act(async () => host.querySelector('.deck2-more').click())
    expect(router.state.location.search).toBe('?event=1')
    const dialog = document.querySelector('[role="dialog"][aria-modal="true"]')
    expect(dialog).not.toBeNull()
    expect(dialog.textContent).toContain('Event 1')
    expect(host.querySelectorAll('.deck-title')).toHaveLength(2) // the deck stays mounted under it
  })

  it('the empty states point somewhere: all decided, or nothing upcoming', async () => {
    feed.initial = [card(1, { liked: true })]
    const decided = await renderPage()
    expect(decided.host.textContent).toContain("You've decided on everything here.")
    expect([...decided.host.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual(['/saved', '/catalog'])
    expect(decided.host.textContent).toContain('Browse the Catalog \u2192')
    expect(decided.host.textContent).not.toContain('\\u2192') // the arrow is an arrow, not its escape
    feed.initial = []
    const none = await renderPage()
    expect(none.host.textContent).toContain('Nothing upcoming right now.')
  })
})
