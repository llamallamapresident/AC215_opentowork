import { describe, expect, it } from 'vitest'
import {
  NO_FILTERS,
  isFiltering,
  matchesFilters,
  matchesQuery,
  matchesTags,
  matchesTypes,
  parseTags,
  queryWords,
  recommendedTags,
  suggestTags,
  tagCounts,
  toggleIn,
  typeCounts,
  typeOf,
  wordMatches,
} from './filters.js'

const event = {
  title: 'Café Chat: AI in Healthcare',
  description: 'Pizza provided.',
  location_name: 'Science Center',
  source_id: 'harvard_seas',
  category: 'academic',
  tags: ['free-food', 'public-health'],
}

describe('search', () => {
  it('splits and folds the query', () => {
    expect(queryWords('  AI   Café ')).toEqual(['ai', 'cafe'])
  })

  it('matches every word anywhere in the event, in any order', () => {
    expect(matchesQuery(event, '')).toBe(true)
    expect(matchesQuery(event, 'healthcare ai')).toBe(true)
    expect(matchesQuery(event, 'cafe')).toBe(true) // accents ignored
    expect(matchesQuery(event, 'pizza science')).toBe(true) // description and place
    expect(matchesQuery(event, 'seas')).toBe(true) // the source name stands in for the organizer
    expect(matchesQuery(event, 'free food')).toBe(true) // tags as shown on the chips
    expect(matchesQuery(event, 'ai career')).toBe(false)
  })
})

describe('tags', () => {
  const feed = [
    { id: 1, tags: ['ai', 'workshop', 'multi-day'], rsvp_status: 'none' },
    { id: 2, tags: ['ai', 'free-food'], rsvp_status: 'none' },
    { id: 3, tags: ['music', 'free-food'], rsvp_status: 'none' },
    { id: 4, tags: ['ai', 'networking'], rsvp_status: 'none' },
  ]

  it('reads the URL and matches any selected tag', () => {
    expect(parseTags('ai, free-food,')).toEqual(['ai', 'free-food'])
    expect(parseTags(null)).toEqual([])
    expect(matchesTags(feed[2], [])).toBe(true)
    expect(matchesTags(feed[2], ['ai', 'music'])).toBe(true)
    expect(matchesTags(feed[2], ['ai'])).toBe(false)
  })

  it('counts tags, most common first, without multi-day', () => {
    expect(tagCounts(feed).slice(0, 2)).toEqual([
      { tag: 'ai', count: 3 },
      { tag: 'free-food', count: 2 },
    ])
    expect(tagCounts(feed).some(({ tag }) => tag === 'multi-day')).toBe(false)
  })

  it('recommends the tags of saved and hearted events first', () => {
    expect(recommendedTags(feed)).toMatchObject({ personal: false, tags: ['ai', 'free-food', 'music', 'networking', 'workshop'] })
    const signals = [{ ...feed[2], liked: true }, { ...feed[3], rsvp_status: 'going' }, feed[0], feed[1]]
    const { tags, personal } = recommendedTags(signals, ['networking'], 3)
    expect(personal).toBe(true)
    expect(tags).toEqual(['ai', 'free-food', 'music']) // networking is already selected
  })

  it('suggests tags as they are typed, prefix matches first', () => {
    const counts = tagCounts([...feed, { tags: ['food-truck', 'fair'] }])
    expect(suggestTags(counts, 'f').map((s) => s.tag)).toEqual(['free-food', 'fair', 'food-truck'])
    expect(suggestTags(counts, 'food').map((s) => s.tag)).toEqual(['free-food', 'food-truck'])
    expect(suggestTags(counts, 'free f').map((s) => s.tag)).toEqual(['free-food'])
    expect(suggestTags(counts, 'f', ['free-food']).map((s) => s.tag)).toEqual(['fair', 'food-truck'])
    expect(suggestTags(counts, '  ')).toEqual([])
  })
})

describe('types', () => {
  const feed = [
    { category: 'career', tags: ['ai'] },
    { category: 'social', tags: ['free-food'] },
    { category: null, tags: [] },
    { category: 'career', tags: ['free-food'] },
  ]

  it('counts events without a category as other', () => {
    expect(typeOf(feed[2])).toBe('other')
    expect(typeCounts(feed)).toEqual({ academic: 0, career: 2, social: 1, other: 1 })
  })

  it('matches any selected type, and combines with tags and the search', () => {
    expect(feed.filter((e) => matchesTypes(e, ['career', 'other']))).toHaveLength(3)
    const f = { ...NO_FILTERS, types: ['career'], tags: ['free-food'] }
    expect(feed.filter((e) => matchesFilters(e, f))).toEqual([feed[3]])
    expect(isFiltering(NO_FILTERS)).toBe(false)
    expect(isFiltering(f)).toBe(true)
  })
})

describe('hiding', () => {
  const feed = [
    { id: 1, category: 'career', tags: ['ai'] },
    { id: 2, category: 'social', tags: ['free-food', 'music'] },
    { id: 3, category: null, tags: ['music'] },
  ]
  const ids = (f) => feed.filter((e) => matchesFilters(e, { ...NO_FILTERS, ...f })).map((e) => e.id)

  it('hides events of a hidden type or with any hidden tag', () => {
    expect(ids({ hideTypes: ['social'] })).toEqual([1, 3])
    expect(ids({ hideTypes: ['other'] })).toEqual([1, 2]) // no category counts as other
    expect(ids({ hideTags: ['music'] })).toEqual([1])
    expect(ids({ tags: ['music'], hideTypes: ['social'] })).toEqual([3])
    expect(isFiltering({ ...NO_FILTERS, hideTags: ['music'] })).toBe(true)
  })

  it('keeps an item in at most one list', () => {
    expect(toggleIn('ai', 'hide', { show: ['ai', 'art'], hide: [] })).toEqual({ show: ['art'], hide: ['ai'] })
    expect(toggleIn('ai', 'show', { show: [], hide: ['ai'] })).toEqual({ show: ['ai'], hide: [] })
    expect(toggleIn('ai', 'hide', { show: [], hide: ['ai'] })).toEqual({ show: [], hide: [] })
  })
})

describe('wordMatches (the Ask page without a model)', () => {
  const ev = (id, title, description = '', days = id) => ({
    id, title, description, tags: [], source_id: 'harvard_seas',
    start_time: new Date(Date.UTC(2026, 10, 1 + days)).toISOString(),
  })
  const events = [
    ev(1, 'Machine learning reading group', 'Papers on transformers.'),
    ev(2, 'Consulting careers panel', 'Talks from three firms.'),
    ev(3, 'AI talks: alignment and safety', 'Three talks on machine learning safety.'),
    ev(4, 'Pizza night', 'Free food in the lounge.'),
  ]

  it('finds the events that mention the real words, most matches first', () => {
    expect(wordMatches(events, 'Any machine learning talks next week?').map((e) => e.id)).toEqual([3, 1, 2])
  })

  it('ignores stop words and punctuation, and matches nothing on them alone', () => {
    expect(wordMatches(events, 'is there anything on?')).toEqual([])
    expect(wordMatches(events, 'food!').map((e) => e.id)).toEqual([4])
  })

  it('caps the list and copes with no events', () => {
    expect(wordMatches(events, 'talks', 1).map((e) => e.id)).toEqual([2]) // one hit each: the sooner one
    expect(wordMatches(null, 'talks')).toEqual([])
  })
})
