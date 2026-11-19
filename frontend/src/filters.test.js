// Catalog's filter model (filters.js): the URL with its defaults, the date windows, the
// word-prefix search, every group's matching, the contextual counts, the For you order,
// the list/strip split with what the window hides, and the chips.
import { describe, expect, it } from 'vitest'
import {
  CATEGORY_OPTIONS,
  DEFAULT_FILTERS,
  activeChips,
  applyFilters,
  bySearchRank,
  catalogView,
  choiceLabel,
  contextualCounts,
  eventFormats,
  eventsPerDay,
  eventTimes,
  filterContext,
  filterCount,
  forYouOrder,
  groupByTier,
  isDayKey,
  isDefault,
  isPersonalized,
  matchesFilters,
  matchesQuery,
  queryWords,
  quickChips,
  readParams,
  searchRank,
  startsPerDay,
  toggleValue,
  whenLabel,
  whenPhrase,
  whenWindow,
  writeParams,
} from './filters.js'

const NOW = new Date(2026, 10, 18, 9) // Wed 18 Nov 2026, 9:00 local
const at = (d, h = 18, m = 0) => new Date(2026, 10, d, h, m).toISOString()
const filters = (changes = {}) => ({ ...DEFAULT_FILTERS, ...changes })
const ids = (list) => list.map((e) => e.id)

describe('the URL', () => {
  it('reads defaults from a bare address and ignores what it cannot read', () => {
    const { filters: f, sort, view } = readParams(new URLSearchParams(''))
    expect(f).toEqual(DEFAULT_FILTERS)
    expect(sort).toBe('date')
    expect(view).toBe('list')
    const odd = readParams(new URLSearchParams('when=someday&types=arts,nope,arts&match=best&saved=yes&sort=date&view=grid&tags=free-food&src=harvard_seas,Bad Id'))
    expect(odd.filters).toEqual(filters({ types: ['arts'], src: ['harvard_seas'] }))
    expect(odd.sort).toBe('date')
    expect(odd.view).toBe('list')
  })

  it('reads every group', () => {
    const { filters: f, sort, view } = readParams(
      new URLSearchParams('q=ai&when=2026-11-21&types=arts,career&time=evening&format=virtual&access=free,ticketed&perks=food-provided&audience=alumni&src=harvard_hks&match=top&saved=1&sort=match&view=map'),
    )
    expect(f).toEqual({
      q: 'ai', when: '2026-11-21', types: ['arts', 'career'], time: ['evening'], format: ['virtual'],
      access: ['free', 'ticketed'], perks: ['food-provided'], audience: ['alumni'], src: ['harvard_hks'], match: 'top', saved: true,
    })
    expect([sort, view]).toEqual(['match', 'map'])
  })

  it('writes only what differs from the defaults, keeps the open event, drops old keys', () => {
    const params = new URLSearchParams('event=12&tags=free-food&hide_types=career&when=any')
    writeParams(params, { filters: { when: '2weeks', types: ['arts'], q: '  ', saved: true, match: 'all' }, sort: 'match', view: 'list' })
    expect(params.toString()).toBe('event=12&types=arts&saved=1&sort=match')
    writeParams(params, { filters: { types: [], saved: false }, sort: 'date', view: 'map' })
    expect(params.toString()).toBe('event=12&view=map')
  })

  it('round-trips through read and write', () => {
    const f = filters({ q: 'jazz night', when: 'weekend', types: ['arts'], time: ['evening', 'weekend'], access: ['free'], src: ['harvard_art_museums'], match: 'good' })
    const params = writeParams(new URLSearchParams(), { filters: f, sort: 'match', view: 'map' })
    expect(readParams(params)).toEqual({ filters: f, sort: 'match', view: 'map' })
  })

  it('tells the defaults apart and counts the choices for the Filters badge', () => {
    expect(isDefault(DEFAULT_FILTERS)).toBe(true)
    expect(isDefault(filters({ q: 'x' }))).toBe(false)
    expect(isDefault(filters({ when: 'any' }))).toBe(false)
    expect(filterCount(DEFAULT_FILTERS)).toBe(0)
    expect(filterCount(filters({ q: 'x' }))).toBe(0) // the search has its own box
    expect(filterCount(filters({ when: 'today', types: ['arts', 'career'], match: 'top', saved: true }))).toBe(5)
  })

  it('knows a real day', () => {
    expect(isDayKey('2026-11-21')).toBe(true)
    expect(isDayKey('2026-02-30')).toBe(false)
    expect(isDayKey('21-11-2026')).toBe(false)
    expect(toggleValue(['a'], 'b')).toEqual(['a', 'b'])
    expect(toggleValue(['a', 'b'], 'a')).toEqual(['b'])
  })
})

describe('date windows', () => {
  const day = (d) => new Date(2026, 10, d)
  it('start at the start of a day', () => {
    expect(whenWindow('today', NOW)).toEqual({ from: day(18), to: day(19) })
    expect(whenWindow('tomorrow', NOW)).toEqual({ from: day(19), to: day(20) })
    expect(whenWindow('week', NOW)).toEqual({ from: day(18), to: day(25) })
    expect(whenWindow('2weeks', NOW)).toEqual({ from: day(18), to: new Date(2026, 11, 2) })
    expect(whenWindow('month', NOW)).toEqual({ from: day(18), to: new Date(2026, 11, 18) })
    expect(whenWindow('any', NOW)).toEqual({ from: null, to: null })
    expect(whenWindow('2026-11-21', NOW)).toEqual({ from: day(21), to: day(22) })
  })

  it('this weekend is the coming Saturday and Sunday, or what is left of it', () => {
    expect(whenWindow('weekend', NOW)).toEqual({ from: day(21), to: day(23) })
    expect(whenWindow('weekend', new Date(2026, 10, 21, 15))).toEqual({ from: day(21), to: day(23) })
    expect(whenWindow('weekend', new Date(2026, 10, 22, 15))).toEqual({ from: day(22), to: day(23) })
  })

  it('names the window', () => {
    expect(whenLabel('2weeks')).toBe('Next 2 weeks')
    expect(whenLabel('weekend')).toBe('This weekend')
    expect(whenLabel('2026-11-21')).toMatch(/21/)
    expect(whenPhrase('2weeks')).toBe('in the next 2 weeks')
    expect(whenPhrase('today')).toBe('today')
    expect(whenPhrase('any')).toBe('')
    expect(whenPhrase('2026-11-21')).toMatch(/^on .*21/)
  })

  it('keeps an event any part of which falls in the window', () => {
    const events = [
      { id: 'tonight', start_time: at(18) },
      { id: 'saturday', start_time: at(21, 14) },
      { id: 'in three weeks', start_time: at(30 + 9) },
      // An exhibition that opened last week and runs to the end of the month.
      { id: 'exhibition', start_time: at(10, 10), end_time: at(30, 17) },
    ]
    const shown = (when) => ids(applyFilters(events, filters({ when }), filterContext(filters({ when }), { now: NOW })))
    expect(shown('today')).toEqual(['tonight', 'exhibition'])
    expect(shown('weekend')).toEqual(['saturday', 'exhibition'])
    expect(shown('2weeks')).toEqual(['tonight', 'saturday', 'exhibition'])
    expect(shown('any')).toEqual(['tonight', 'saturday', 'in three weeks', 'exhibition'])
  })
})

describe('search', () => {
  const event = {
    title: 'Café Chat: AI in Healthcare',
    description: 'Pizza provided. Said to be popular.',
    location_name: 'Science Center',
    source_id: 'harvard_seas',
    category: 'academic',
    subcategories: ['panel-discussion'],
    general_tags: ['food-provided'],
    tags: ['public-health'],
  }

  it('splits and folds the query into words', () => {
    expect(queryWords('  AI   Café ')).toEqual(['ai', 'cafe'])
    expect(queryWords('AI/ML, pre-K')).toEqual(['ai', 'ml', 'pre', 'k'])
  })

  it('matches every word at the start of a word, anywhere, in any order', () => {
    expect(matchesQuery(event, '')).toBe(true)
    expect(matchesQuery(event, 'healthcare ai')).toBe(true)
    expect(matchesQuery(event, 'cafe')).toBe(true) // accents ignored
    expect(matchesQuery(event, 'pizza science')).toBe(true) // description and place
    expect(matchesQuery(event, 'health')).toBe(true) // a prefix: Healthcare
    expect(matchesQuery(event, 'seas')).toBe(true) // the source's label
    expect(matchesQuery(event, 'panel food')).toBe(true) // taxonomy labels
    expect(matchesQuery(event, 'ai career')).toBe(false)
  })

  it('no longer matches inside a word', () => {
    expect(matchesQuery({ title: 'Said and done', description: 'A department party' }, 'ai')).toBe(false)
    expect(matchesQuery({ title: 'Said and done', description: 'A department party' }, 'art')).toBe(false)
    expect(matchesQuery({ title: 'Workshop on art' }, 'work art')).toBe(true)
  })
})

describe('the groups', () => {
  const ev = (id, extra) => ({ id, start_time: at(19, 18), category: 'academic', general_tags: [], source_id: 'harvard_seas', ...extra })

  it('reads the time of day from the timing tags, else from the clock', () => {
    expect(eventTimes(ev(1, { general_tags: ['evening', 'weekend'] }))).toEqual(['evening', 'weekend'])
    expect(eventTimes(ev(2, { start_time: at(21, 10) }))).toEqual(['morning', 'weekend']) // untagged: Saturday 10:00
    expect(eventTimes(ev(3, { start_time: at(19, 13) }))).toEqual(['afternoon'])
    expect(eventTimes(ev(4, { general_tags: ['all-day'] }))).toEqual([]) // all day has no time of day
  })

  it('reads the format from the tags, else from the place', () => {
    expect(eventFormats(ev(1, { general_tags: ['hybrid'] }))).toEqual(['hybrid'])
    expect(eventFormats(ev(2, { location_name: 'Online (Zoom)' }))).toEqual(['virtual'])
    expect(eventFormats(ev(3, { location_name: 'Science Center' }))).toEqual(['in-person'])
    expect(eventFormats(ev(4, {}))).toEqual([])
  })

  it('ORs within a group and ANDs across groups', () => {
    const events = [
      ev(1, { category: 'arts', general_tags: ['free', 'evening'] }),
      ev(2, { category: 'career', general_tags: ['ticketed', 'evening'] }),
      ev(3, { category: 'arts', general_tags: ['ticketed', 'morning'], source_id: 'harvard_hks' }),
      ev(4, { category: 'nonsense', general_tags: ['food-provided', 'grad-students'] }),
    ]
    const shown = (changes) => ids(applyFilters(events, filters(changes), filterContext(filters(changes), { now: NOW })))
    expect(shown({ types: ['arts', 'career'] })).toEqual([1, 2, 3])
    expect(shown({ types: ['other'] })).toEqual([4]) // an unknown category counts as Other
    expect(shown({ types: ['arts'], access: ['ticketed'] })).toEqual([3])
    expect(shown({ access: ['free', 'ticketed'], time: ['evening'] })).toEqual([1, 2])
    expect(shown({ perks: ['food-provided'], audience: ['grad-students'] })).toEqual([4])
    expect(shown({ src: ['harvard_hks'] })).toEqual([3])
  })

  it('applies the match ladder only to a personalized user', () => {
    const events = [ev(1, { match: 'top' }), ev(2, { match: 'good' }), ev(3, { match: 'fair' }), ev(4, { match: 'low' })]
    expect(isPersonalized(events)).toBe(true)
    expect(isPersonalized([ev(1, { match: null })])).toBe(false)
    const shown = (match, personalized) => ids(applyFilters(events, filters({ match }), filterContext(filters({ match }), { now: NOW, personalized })))
    expect(shown('top', true)).toEqual([1])
    expect(shown('good', true)).toEqual([1, 2])
    expect(shown('all', true)).toEqual([1, 2, 3, 4])
    expect(shown('top', false)).toEqual([1, 2, 3, 4]) // ignored: no tiers yet
  })

  it('Saved keeps what the user is going to, said Maybe to, or hearted', () => {
    const events = [ev(1, { rsvp_status: 'going' }), ev(2, { rsvp_status: 'interested' }), ev(3, { liked: true }), ev(4, { rsvp_status: 'none' })]
    expect(ids(applyFilters(events, filters({ saved: true }), filterContext(filters(), { now: NOW })))).toEqual([1, 2, 3])
  })

  it('can leave groups out', () => {
    const f = filters({ types: ['career'] })
    expect(matchesFilters(ev(1, {}), f, filterContext(f, { now: NOW }))).toBe(false)
    expect(matchesFilters(ev(1, {}), f, filterContext(f, { now: NOW }), ['types'])).toBe(true)
  })
})

describe('contextual counts', () => {
  const ev = (id, category, tags, day = 19) => ({ id, category, general_tags: tags, start_time: at(day), source_id: 'harvard_seas' })
  const events = [
    ev(1, 'arts', ['free']),
    ev(2, 'arts', ['ticketed']),
    ev(3, 'career', ['free']),
    ev(4, 'career', ['free'], 30 + 10), // after the default window
  ]

  it('counts each group with every other group applied', () => {
    const counts = contextualCounts(events, filters({ types: ['arts'] }), { now: NOW })
    expect(counts.total).toBe(2)
    // Type counts ignore the Type choice itself, so Career still says what picking it adds.
    expect(counts.types).toEqual({ arts: 2, career: 1 })
    // Access counts keep Type = arts.
    expect(counts.access).toEqual({ free: 1, ticketed: 1 })
    // Each window with everything else applied: only the two arts events, tomorrow.
    expect(counts.when.tomorrow).toBe(2)
    expect(counts.when.any).toBe(2)
    expect(counts.when.today).toBe(0)
  })

  it('counts every window when nothing else is set, the later event included', () => {
    const counts = contextualCounts(events, DEFAULT_FILTERS, { now: NOW })
    expect(counts.total).toBe(3)
    expect(counts.when['2weeks']).toBe(3)
    expect(counts.when.any).toBe(4)
    expect(counts.types).toEqual({ arts: 2, career: 1 })
  })

  it('counts the match ladder with everything else applied', () => {
    const tiered = [{ ...events[0], match: 'top' }, { ...events[1], match: 'good' }, { ...events[2], match: 'low' }]
    const counts = contextualCounts(tiered, filters({ match: 'top' }), { now: NOW, personalized: true })
    expect(counts.total).toBe(1)
    expect(counts.match).toEqual({ all: 3, good: 2, top: 1 })
  })
})

describe('For you', () => {
  it('orders by tier, then score, then soonest, never by array order', () => {
    const events = [
      { id: 1, match: 'fair', score: 0.9, start_time: at(19) },
      { id: 2, match: 'top', score: 0.5, start_time: at(25) },
      { id: 3, match: 'top', score: 0.7, start_time: at(26) },
      { id: 4, match: 'good', score: 0.3, start_time: at(20) },
      { id: 5, match: 'low', score: 2, start_time: at(19) },
      { id: 6, match: 'good', score: 0.3, start_time: at(19) },
    ]
    expect(ids(forYouOrder(events))).toEqual([3, 2, 6, 4, 1, 5])
  })

  it('without tiers, by score', () => {
    const events = [
      { id: 1, match: null, score: 0.1, start_time: at(19) },
      { id: 2, match: null, score: 0.4, start_time: at(25) },
      { id: 3, match: null, score: null, start_time: at(18) },
    ]
    expect(ids(forYouOrder(events))).toEqual([2, 1, 3])
  })

  it('cuts the ordered list into its tiers, keeping the order and leaving out empty ones', () => {
    const events = [
      { id: 3, match: 'top' },
      { id: 2, match: 'top' },
      { id: 1, match: 'fair' },
      { id: 7, match: null },
      { id: 5, match: 'low' },
    ]
    const sections = groupByTier(events)
    expect(sections.map((s) => [s.key, ids(s.events)])).toEqual([
      ['top', [3, 2]],
      ['fair', [1, 7]],
      ['low', [5]],
    ])
    expect(sections[0]).toMatchObject({ title: 'Top picks', subtitle: 'Your strongest matches' })
  })
})

describe("Catalog's lists", () => {
  const events = [
    { id: 1, title: 'Talk', start_time: at(19), category: 'academic' },
    { id: 2, title: 'Exhibition', start_time: at(10, 10), end_time: at(30, 17), category: 'arts' },
    { id: 3, title: 'Later talk', start_time: at(30 + 5), category: 'academic' },
    { id: 4, title: 'Much later talk', start_time: at(30 + 20), category: 'academic' },
  ]

  it('splits the tiles from the multi-day strip and says what the window hides', () => {
    const view = catalogView(events, DEFAULT_FILTERS, { now: NOW })
    expect(ids(view.tiles)).toEqual([1])
    expect(ids(view.multiDay)).toEqual([2])
    expect(ids(view.matches)).toEqual([1, 2])
    expect(view.hidden.count).toBe(2)
    expect(view.hidden.after).toEqual(new Date(2026, 11, 1)) // the window's last day
  })

  it('hides nothing at any date, and says "other dates" around a picked day', () => {
    expect(catalogView(events, filters({ when: 'any' }), { now: NOW }).hidden).toEqual({ count: 0, after: null })
    const picked = catalogView(events, filters({ when: '2026-12-05' }), { now: NOW })
    expect(ids(picked.tiles)).toEqual([3])
    expect(picked.hidden.count).toBe(3)
    expect(picked.hidden.after).toBeNull() // some are before the day
  })

  it('counts starts per day for the calendar, the past on today', () => {
    const counts = startsPerDay(events, NOW)
    expect(counts.get('2026-11-18')).toBe(1) // the exhibition began earlier
    expect(counts.get('2026-11-19')).toBe(1)
    expect(counts.get('2026-12-05')).toBe(1)
  })

  it("counts every day an event is on for the calendar, as the date presets do", () => {
    const counts = eventsPerDay(events, NOW)
    // The exhibition (Nov 10 to Nov 30) counts on each of its days from today, so a day's
    // number is what picking that day lists, and today's is the Today preset's.
    expect(counts.get('2026-11-18')).toBe(1)
    expect(counts.get('2026-11-19')).toBe(2)
    expect(counts.get('2026-11-30')).toBe(1)
    expect(counts.get('2026-12-01')).toBe(undefined)
    expect(counts.get('2026-12-05')).toBe(1)
    const today = contextualCounts(events, DEFAULT_FILTERS, { now: NOW }).when.today
    expect(counts.get('2026-11-18')).toBe(today)
    expect(counts.get('2026-11-17')).toBe(undefined) // nothing before today
  })
})

describe('chips', () => {
  it('shows Top picks only to a personalized user, and toggles each quick chip', () => {
    expect(quickChips(false).map((c) => c.key)).not.toContain('top')
    expect(quickChips(true).map((c) => c.key)).toEqual(['top', 'free', 'food', 'in-person', 'evening', 'weekend', 'saved'])
    const chip = (key) => quickChips(true).find((c) => c.key === key)
    const f = filters({ access: ['walk-in'] })
    expect(chip('free').on(f)).toBe(false)
    expect(chip('free').toggle(f)).toEqual({ access: ['walk-in', 'free'] })
    expect(chip('weekend').toggle(filters({ when: 'weekend' }))).toEqual({ when: '2weeks' })
    expect(chip('top').toggle(f)).toEqual({ match: 'top' })
    expect(chip('saved').toggle(filters({ saved: true }))).toEqual({ saved: false })
  })

  it('lists active filters that have no quick chip, each with its removal', () => {
    const f = filters({ types: ['arts'], access: ['free', 'walk-in'], time: ['evening', 'morning'], src: ['harvard_seas'], match: 'good', when: 'any', q: 'jazz' })
    const chips = activeChips(f, true)
    expect(chips.map((c) => c.label)).toEqual(['Good matches', 'Arts & Culture', 'Mornings', 'Walk-ins welcome', 'Harvard SEAS'])
    expect(chips.find((c) => c.label === 'Walk-ins welcome').remove).toEqual({ access: ['free'] })
    expect(activeChips(filters({ match: 'good' }), false)).toEqual([]) // no tiers: the ladder does nothing
  })

  it('names every choice', () => {
    expect(CATEGORY_OPTIONS).toEqual(['career', 'academic', 'social', 'arts', 'wellness', 'community', 'other'])
    expect(choiceLabel('types', 'community')).toBe('Community & Civic')
    expect(choiceLabel('access', 'harvard-id-required')).toBe('Harvard ID required')
    expect(choiceLabel('src', 'manual')).toBe('Yardbird')
    expect(choiceLabel('time', 'weekend')).toBe('Weekends')
    expect(choiceLabel('format', 'virtual')).toBe('Online') // as the quiz and the place line say
    expect(choiceLabel('format', 'hybrid')).toBe('Hybrid')
  })
})


describe('search order', () => {
  const recital = { id: 1, title: 'Midday Organ Recital', description: 'Bach on the Busch-Reisinger organ.' }
  const organs = { id: 2, title: 'Pipe organs of Boston', description: '' }
  const talk = { id: 3, title: 'Careers in Climate', description: 'Hosted by the student organ committee.' }
  const noise = { id: 4, title: 'Careers in Climate & Sustainability', description: 'For organizations hiring.' }

  it('ranks whole words in the title, then whole words anywhere, then word starts', () => {
    expect(searchRank(recital, 'organ')).toBe(0)
    expect(searchRank(organs, 'organ')).toBe(0) // a plural is the word
    expect(searchRank(talk, 'organ')).toBe(1)
    expect(searchRank(noise, 'organ')).toBe(2)
    expect(searchRank(recital, 'midday recital')).toBe(0)
    expect(searchRank(recital, 'organ bach')).toBe(1)
    expect(searchRank(noise, '')).toBe(0)
  })

  it('puts the best answers first, keeping the sort within each rank', () => {
    expect(ids(bySearchRank([noise, talk, recital, organs], 'organ'))).toEqual([1, 2, 3, 4])
    expect(ids(bySearchRank([organs, noise, recital], 'organ'))).toEqual([2, 1, 4])
    const list = [noise, talk, recital]
    expect(bySearchRank(list, '  ')).toBe(list) // no query: the same list
  })
})
