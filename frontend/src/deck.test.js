// The deck's decision helpers (pages/Discover.jsx) and its card art (art.js):
// the details sheet opens AND closes, the RSVP bar appears once per heart and
// never resurfaces on its own, and the generative backdrops are stable per event.
import { describe, expect, it } from 'vitest'
import {
  barAfter, fitTitleSize, hideDecided, isPass, reasonLabel, sheetShouldClose, TITLE_SIZES, toggleExpanded,
  whyDots, whyGroups, whyHeadline, whyLines,
} from './pages/Discover.jsx'
import { aurora, hashSeed } from './art.js'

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

describe('the RSVP bar', () => {
  it('a heart offers, going confirms, and it can be dismissed', () => {
    let bar = barAfter(null, { type: 'liked', id: 3 })
    expect(bar).toEqual({ id: 3, phase: 'offer' })
    bar = barAfter(bar, { type: 'going', id: 3 })
    expect(bar).toEqual({ id: 3, phase: 'saved' })
    expect(barAfter(bar, { type: 'dismiss' })).toBeNull()
  })

  it('taking the like back clears its bar, and only its bar', () => {
    const bar = { id: 3, phase: 'offer' }
    expect(barAfter(bar, { type: 'left', id: 3 })).toBeNull()
    expect(barAfter(bar, { type: 'left', id: 8 })).toBe(bar)
  })

  it('ignores anything it does not know', () => {
    const bar = { id: 3, phase: 'offer' }
    expect(barAfter(bar, { type: 'scrolled' })).toBe(bar)
  })
})

describe('the card art', () => {
  const event = { id: 42, title: 'Jazz at the Yard', category: 'arts' }

  it('is deterministic per event', () => {
    expect(aurora(event)).toBe(aurora({ ...event }))
    expect(hashSeed('42:Jazz at the Yard')).toBe(hashSeed('42:Jazz at the Yard'))
  })

  it('differs between events, so no two cards look alike', () => {
    expect(aurora(event)).not.toBe(aurora({ ...event, id: 43 }))
    expect(aurora(event)).not.toBe(aurora({ ...event, category: 'career' }))
  })

  it('ends on the category gradient and holds 2-3 aurora blobs', () => {
    const css = aurora(event)
    expect(css).toContain('#6a3d9a') // arts base
    const blobs = css.match(/radial-gradient/g).length
    expect(blobs).toBeGreaterThanOrEqual(2)
    expect(blobs).toBeLessThanOrEqual(3)
  })

  it('an unknown category falls back rather than throwing', () => {
    expect(aurora({ id: 1, title: 'x', category: 'mystery' })).toContain('#4a4e57')
  })
})

describe('what the deck shows', () => {
  const cards = [
    { id: 1, liked: false, rsvp_status: 'none' },
    { id: 2, liked: true, rsvp_status: 'none' },
    { id: 3, liked: false, rsvp_status: 'going' },
    { id: 4, liked: false, rsvp_status: 'interested' },
    { id: 5 },
  ]

  it('hides cards the user has already decided on', () => {
    expect(hideDecided(cards, new Set()).map((c) => c.id)).toEqual([1, 5])
  })

  it('keeps a card decided during this visit, so nothing vanishes under the thumb', () => {
    expect(hideDecided(cards, new Set([2, 3])).map((c) => c.id)).toEqual([1, 2, 3, 5])
  })
})

describe('why a card is here', () => {
  it('names the five reasons and nothing else', () => {
    expect(reasonLabel('for-you')).toBe('For you')
    expect(reasonLabel('people-like-you')).toBe('People like you')
    expect(reasonLabel('popular')).toBe('Popular')
    expect(reasonLabel('soon')).toBe('Soon')
    expect(reasonLabel('explore')).toBe('Worth a look')
    expect(reasonLabel(null)).toBeNull()
    expect(reasonLabel('nearby')).toBeNull() // a reason the backend may add later: no mark, no error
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

  it('the sheet lists the terms of the score with their weights, tags left out', () => {
    expect(whyLines(scored)).toEqual([
      { kind: 'for-you', label: 'You like Harvard Kennedy School events', detail: 'From your hearts and saves.', weight: 0.62 },
      { kind: 'soon', label: 'Starts in 2 days', detail: 'Sooner events rank a little higher.', weight: 0.15 },
      { kind: 'held-back', label: 'You often pass on evening events', detail: 'From the cards like this you passed on.', weight: -0.31 },
    ])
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

  it('the footnote is the first term that pulls the card up, in the backend\'s words', () => {
    expect(whyHeadline(scored)).toBe('You like Harvard Kennedy School events')
    const heldFirst = { reasons: [scored.reasons[2], scored.reasons[1]] }
    expect(whyHeadline(heldFirst)).toBe('Starts in 2 days')           // never a term that holds it back
    expect(whyHeadline({ reasons: [scored.reasons[2]] })).toBeNull()
    expect(whyHeadline({ reasons: [{ kind: 'explore', label: 'Something different for you', weight: null }] }))
      .toBe('Something different for you')
    expect(whyHeadline({ reason: 'popular' })).toBe('Popular')          // an older backend: the label alone
    expect(whyHeadline({ reason: null, reasons: [] })).toBeNull()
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
