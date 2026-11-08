// picks.js: the day's picks become deck cards whose why is the model's sentence.
import { describe, expect, it } from 'vitest'
import { AI_REASON_DETAIL, cardsFromPicks } from './picks.js'
import { whyGroups, whyHeadline, whyLines } from './pages/Discover.jsx'

const pick = (id, reason) => ({ event: { id, title: `Event ${id}`, liked: false, rsvp_status: 'none', tags: [] }, reason })

describe('cardsFromPicks', () => {
  it('keeps the event and makes the reason its why', () => {
    const [card] = cardsFromPicks([pick(7, 'You asked for jazz; this is jazz.')])
    expect(card.id).toBe(7)
    expect(card.title).toBe('Event 7')
    expect(card.reason).toBe('ai')
    expect(whyHeadline(card)).toBe('You asked for jazz; this is jazz.')
    const lines = whyLines(card)
    expect(lines).toHaveLength(1)
    expect(lines[0]).toMatchObject({ kind: 'ai', label: 'You asked for jazz; this is jazz.', detail: AI_REASON_DETAIL, weight: null })
    // No weight: it pulls the card up like the variety pass, with no strength dots.
    expect(whyGroups(lines)).toMatchObject({ holding: [], max: 0 })
    expect(whyGroups(lines).pulling).toHaveLength(1)
  })

  it('copes with a blank reason and with nothing', () => {
    expect(whyHeadline(cardsFromPicks([pick(1, '  ')])[0])).toBe('Picked for you')
    expect(cardsFromPicks([])).toEqual([])
    expect(cardsFromPicks(undefined)).toEqual([])
  })
})
