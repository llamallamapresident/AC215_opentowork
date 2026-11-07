// profile.js: the vocabulary the questionnaire offers and the form <-> saved-shape helpers.
import { describe, expect, it } from 'vitest'
import taxonomy from '../../contracts/taxonomy.json'
import {
  CATEGORIES, LIMITS, SOURCES, TAG_GROUPS,
  emptyProfile, fromSaved, isEmptyProfile, joinList, splitList, toSaved, toggle, toggleCategory,
} from './profile.js'

describe('the vocabulary the pickers offer', () => {
  it('offers every category but the fallback, with its subcategories', () => {
    const slugs = CATEGORIES.map((c) => c.slug)
    expect(slugs).not.toContain('other')
    expect(slugs).toHaveLength(taxonomy.categories.length - 1)
    expect(CATEGORIES.find((c) => c.slug === 'career').subcategories.map((s) => s.slug)).toContain('career-fair')
  })

  it('groups the general tags as the taxonomy does, every tag once', () => {
    const slugs = TAG_GROUPS.flatMap((g) => g.tags.map((t) => t.slug))
    expect([...slugs].sort()).toEqual(taxonomy.general.map((t) => t.slug).sort())
    expect(TAG_GROUPS.map((g) => g.label)).toContain('Cost and access')
  })

  it('lists each source once, with a readable name', () => {
    expect(SOURCES.map((s) => s.slug)).toContain('harvard_seas')
    expect(new Set(SOURCES.map((s) => s.slug)).size).toBe(SOURCES.length)
    expect(SOURCES.find((s) => s.slug === 'harvard_seas').label).toBe('Harvard SEAS')
  })
})

describe('the form and the saved shape', () => {
  it('saves only what was filled in, trimmed, so a skipped questionnaire is {}', () => {
    expect(toSaved(emptyProfile())).toEqual({})
    expect(isEmptyProfile(emptyProfile())).toBe(true)
    expect(isEmptyProfile({})).toBe(true)
    const form = { ...emptyProfile(), categories: ['arts'], about: '  Junior.  ', interests: ['jazz'] }
    expect(toSaved(form)).toEqual({ categories: ['arts'], about: 'Junior.', interests: ['jazz'] })
    expect(isEmptyProfile(form)).toBe(false)
  })

  it('loads a saved profile into the full form shape and drops unknown keys', () => {
    expect(fromSaved({})).toEqual(emptyProfile())
    expect(fromSaved(undefined)).toEqual(emptyProfile())
    const form = fromSaved({ tags: ['free'], availability: 'Evenings', extra: 1 })
    expect(form.tags).toEqual(['free'])
    expect(form.availability).toBe('Evenings')
    expect(form).not.toHaveProperty('extra')
    expect(form.categories).toEqual([])
  })

  it('round-trips a full profile', () => {
    const saved = {
      categories: ['arts'], subcategories: ['exhibition'], tags: ['free'], sources: ['harvard_gazette'],
      about: 'x', interests: ['a', 'b'], looking_for: 'y', avoid: ['c'], availability: 'z',
    }
    expect(toSaved(fromSaved(saved))).toEqual(saved)
  })
})

describe('picking', () => {
  it('toggle adds, then removes', () => {
    expect(toggle([], 'a')).toEqual(['a'])
    expect(toggle(['a', 'b'], 'a')).toEqual(['b'])
  })

  it('unpicking a category drops its subcategories, and only its own', () => {
    let form = { ...emptyProfile(), categories: ['arts', 'social'], subcategories: ['exhibition', 'games-trivia'] }
    form = toggleCategory(form, 'arts')
    expect(form.categories).toEqual(['social'])
    expect(form.subcategories).toEqual(['games-trivia'])
    expect(toggleCategory(form, 'arts').categories).toEqual(['social', 'arts'])
  })

  it('splits a comma list: trimmed, blanks out, duplicates out, capped', () => {
    expect(splitList(' jazz, ML talks ,, Jazz, trivia')).toEqual(['jazz', 'ML talks', 'trivia'])
    expect(splitList('a,b,c', 2)).toEqual(['a', 'b'])
    expect(splitList('')).toEqual([])
    expect(splitList(null)).toEqual([])
    expect(splitList('x'.repeat(80))[0]).toHaveLength(60)
    expect(joinList(['a', 'b'])).toBe('a, b')
  })

  it('knows the schema limits', () => {
    expect(LIMITS.interests).toBe(10)
    expect(LIMITS.about).toBe(300)
    expect(LIMITS.subcategories).toBe(20)
  })
})
