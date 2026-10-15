import { describe, expect, it } from 'vitest'
import { matchesQuery, queryWords } from './filters.js'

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
