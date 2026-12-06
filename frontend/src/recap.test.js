// The recap's rules (src/recap.js): which story slides a recap gets, what they say, and
// the geometry of its pictures. The recap object is a trimmed GET /me/recap answer, the
// shape backend/app/recap.py returns (contracts/openapi.yaml Recap).
import { describe, expect, it } from 'vitest'
import {
  LEVELS, SLIDE_MS, SLIDE_MS_LONG, arcPoints, calendarFacts, changeLine, choosyLine, clockWedges, dayLabel, formatNumber,
  funnelRows, goalParts, hourLabel, isMapped, journey, lastMonthKey, level, markSeen, monthCells, monthGoal, nextMonthKey,
  pastWhen, peakWindow, periodOptions, plural, polar, rankLine, readSeen, recapIsNew, shareText, slideMs, storyScenes,
  topicRows, weekdayRows, yearWeeks,
} from './recap.js'

const place = (name, lat, lng) => ({ location_name: name, location_lat: lat, location_lng: lng })
const HFA = place('Harvard Film Archive', 42.373704, -71.114276)
const SEC = place('Science and Engineering Complex', 42.363197, -71.127278)
const BPL = place('Boston Public Library', 42.349292, -71.078147)

function recapOf(overrides = {}) {
  const base = {
    period: { key: '2026-11', kind: 'month', name: 'November', label: 'November 2026', complete: true },
    previous: { key: '2026-10', label: 'October 2026', name: 'October', went: 12 },
    periods: [
      { key: '2026-12', kind: 'month', label: 'December 2026', complete: false, went: 2 },
      { key: '2026-11', kind: 'month', label: 'November 2026', complete: true, went: 16 },
      { key: '2026', kind: 'year', label: '2026', complete: false, went: 18 },
    ],
    totals: { went: 16, planned: 0, hours: 23, places: 13, schools: 5, categories: 5, km: 14.6, eyed: 5, hearts: 23, turned_down: 9, seen: 190, with_friends: 7, food: 1, evening: 9 },
    rank: { percentile: 95, population: 20 },
    events: [],
    places: [{ name: 'Harvard Film Archive', lat: 42.37, lng: -71.11, count: 3 }],
    home_base: null,
    farthest: null,
    banks: ['allston', 'cambridge'],
    categories: [
      { slug: 'arts', label: 'Arts & Culture', count: 7, share: 0.438, first_time: false },
      { slug: 'career', label: 'Career', count: 3, share: 0.188, first_time: true },
    ],
    subcategories: [],
    keywords: [],
    sources: [],
    rhythm: { hours: Array(24).fill(0), weekdays: [1, 3, 1, 5, 1, 4, 1], grid: [], timed: 16, busiest_weekday: 'Thursday' },
    calendar: { days: [], active_days: 11, day_streak: 3, week_streak: 4, busiest_week: { start: '2026-11-09', count: 6 } },
    friends: [{ username: 'maya_k', count: 4 }],
    persona: { key: 'arts', emoji: '🦚', name: 'The Peacock', line: '', why: '' },
    badges: [],
    next: { planned: 3, goal: 17, picks: [] },
  }
  return { ...base, ...overrides, totals: { ...base.totals, ...overrides.totals } }
}

describe('the story', () => {
  it('has a slide for each finding, in order', () => {
    expect(storyScenes(recapOf())).toEqual(['cover', 'count', 'funnel', 'map', 'topics', 'rhythm', 'calendar', 'friends', 'bird', 'badges', 'next'])
  })

  it('leaves out the slides with nothing to show', () => {
    const quiet = recapOf({ places: [], friends: [], rhythm: { hours: Array(24).fill(0), weekdays: Array(7).fill(0), timed: 0 } })
    expect(storyScenes(quiet)).toEqual(['cover', 'count', 'funnel', 'topics', 'calendar', 'bird', 'badges', 'next'])
    expect(storyScenes(recapOf({ totals: { seen: 0 } }))).not.toContain('funnel')
  })

  it('tells a period with no events in three slides that point ahead', () => {
    expect(storyScenes(recapOf({ totals: { went: 0 } }))).toEqual(['cover', 'bird', 'next'])
    expect(storyScenes(null)).toEqual([])
  })

  it('gives the slides with more to take in longer', () => {
    expect(slideMs('map')).toBe(SLIDE_MS_LONG)
    expect(slideMs('cover')).toBe(SLIDE_MS)
    expect(SLIDE_MS_LONG).toBeGreaterThan(SLIDE_MS)
  })
})

describe('words', () => {
  it('counts in words', () => {
    expect(plural(1, 'event')).toBe('1 event')
    expect(plural(16, 'event')).toBe('16 events')
    expect(plural(1.5, 'hour')).toBe('1.5 hours')
    expect(plural(2, 'day out', 'days out')).toBe('2 days out')
    expect(formatNumber(1234.56)).toBe('1,234.6')
  })

  it('compares with the period before', () => {
    expect(changeLine(recapOf())).toBe('4 more than October.')
    expect(changeLine(recapOf({ totals: { went: 10 } }))).toBe('2 fewer than October.')
    expect(changeLine(recapOf({ totals: { went: 12 } }))).toBe('The same as October.')
    expect(changeLine(recapOf({ previous: { name: 'October', went: 0 } }))).toBe('Up from none in October.')
    expect(changeLine(recapOf({ totals: { went: 0 }, previous: { name: 'October', went: 0 } }))).toBeNull()
  })

  it('says the rank only when it flatters', () => {
    expect(rankLine({ percentile: 95, population: 20 })).toBe('More events than 95% of students on Yardbird.')
    expect(rankLine({ percentile: 50, population: 20 })).toBe('More events than 50% of students on Yardbird.')
    expect(rankLine({ percentile: 30, population: 20 })).toBeNull()
    expect(rankLine(null)).toBeNull()
  })

  it('draws the funnel on one scale', () => {
    const rows = funnelRows({ seen: 200, hearts: 20, went: 10 })
    expect(rows.map((r) => [r.key, r.share])).toEqual([['seen', 1], ['hearts', 0.1], ['went', 0.05]])
    // A Going made before the period can outnumber what crossed the screen in it.
    expect(funnelRows({ seen: 0, hearts: 0, went: 2 }).map((r) => r.share)).toEqual([0, 0, 1])
    expect(choosyLine({ seen: 190, went: 16 })).toBe('You went to about 1 in every 12 events you saw.')
    expect(choosyLine({ seen: 20, went: 16 })).toBeNull()
    expect(choosyLine({ seen: 10, went: 0 })).toBeNull()
  })

  it('ranks the topics against the biggest, the first picked out', () => {
    const rows = topicRows(recapOf().categories)
    expect(rows.map((r) => [r.slug, r.top, Math.round(r.share * 100)])).toEqual([['arts', true, 100], ['career', false, 43]])
    expect(topicRows([])).toEqual([])
  })

  it('writes a share line, with the bird once it has hatched', () => {
    expect(shareText(recapOf())).toBe('My November 2026 on Yardbird: 16 events, 13 places, 23 hours. My bird: the Peacock 🦚')
    const egg = recapOf({ totals: { went: 0, places: 0, hours: 0 }, persona: { key: 'egg', emoji: '🥚', name: 'Still in the nest' } })
    expect(shareText(egg)).toBe('My November 2026 on Yardbird: 0 events.')
  })
})

describe('periods and the goal', () => {
  it('offers every period, saying which are still going', () => {
    expect(periodOptions(recapOf().periods)).toEqual([
      { value: '2026-12', kind: 'month', label: 'December 2026 so far', detail: '2 events' },
      { value: '2026-11', kind: 'month', label: 'November 2026', detail: '16 events' },
      { value: '2026', kind: 'year', label: '2026 so far', detail: '18 events' },
    ])
    expect(periodOptions([{ key: '2026-10', kind: 'month', label: 'October 2026', complete: true, went: 0 }])[0].detail).toBe('No events')
  })

  it('steps months and finds last month', () => {
    expect(nextMonthKey('2026-11')).toBe('2026-12')
    expect(nextMonthKey('2026-12')).toBe('2027-01')
    expect(lastMonthKey(new Date(2026, 11, 5))).toBe('2026-11')
    expect(lastMonthKey(new Date(2027, 0, 2))).toBe('2026-12')
  })

  it('calls last month new in the first week, until it is opened', () => {
    expect(recapIsNew(new Date(2026, 11, 1), null)).toBe(true)
    expect(recapIsNew(new Date(2026, 11, 7), '2026-10')).toBe(true)
    expect(recapIsNew(new Date(2026, 11, 3), '2026-11')).toBe(false)
    expect(recapIsNew(new Date(2026, 11, 8), null)).toBe(false)
  })

  it('remembers what was opened, and copes without storage', () => {
    const store = new Map()
    const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) }
    expect(readSeen(storage)).toBeNull()
    markSeen('2026-11', storage)
    expect(readSeen(storage)).toBe('2026-11')
    const broken = { getItem: () => { throw new Error('denied') }, setItem: () => { throw new Error('denied') } }
    expect(readSeen(broken)).toBeNull()
    expect(() => markSeen('2026-11', broken)).not.toThrow()
  })

  it('sets beating last month as the goal of the month under way', () => {
    expect(monthGoal(recapOf())).toEqual({ key: '2026-12', name: 'December', went: 2, goal: 17, planned: 3 })
    // Not for a year, a month still going, or an older month.
    expect(monthGoal(recapOf({ period: { key: '2026', kind: 'year', complete: false } }))).toBeNull()
    expect(monthGoal(recapOf({ period: { key: '2026-12', kind: 'month', complete: false } }))).toBeNull()
    expect(monthGoal(recapOf({ period: { key: '2026-09', kind: 'month', complete: true } }))).toBeNull()
  })

  it('splits the goal bar into done, planned and the rest', () => {
    expect(goalParts({ went: 2, planned: 3, goal: 10 })).toEqual({ done: 0.2, planned: 0.3, mark: 1, reached: false })
    // Past the goal, the bar grows to hold it all and the mark moves in.
    expect(goalParts({ went: 8, planned: 4, goal: 10 })).toEqual({ done: 8 / 12, planned: 4 / 12, mark: 10 / 12, reached: false })
    expect(goalParts({ went: 10, planned: 0, goal: 10 }).reached).toBe(true)
  })
})

describe('the clock and the week', () => {
  it('names hours both ways', () => {
    expect(hourLabel(0)).toBe('12 AM')
    expect(hourLabel(12)).toBe('12 PM')
    expect(hourLabel(16)).toBe('4 PM')
    expect(hourLabel(9, false)).toBe('09:00')
  })

  // The labels keep AM and PM on the line of their number, with a no-break space.
  const NB = '\u00a0'

  it('names the busiest hour, or the window a run of tied hours makes', () => {
    const hours = Array(24).fill(0)
    expect(peakWindow(hours)).toBeNull()
    hours[16] = 3
    expect(peakWindow(hours)).toEqual({ hours: [16], label: `4${NB}PM` })
    // Tied hours that run on from each other are one window...
    hours[17] = 3
    hours[18] = 3
    expect(peakWindow(hours)).toEqual({ hours: [16, 17, 18], label: `4–7${NB}PM` })
    expect(peakWindow(hours, false)).toEqual({ hours: [16, 17, 18], label: '16–19' })
    // ...tied hours apart are the earliest alone.
    hours[17] = 1
    expect(peakWindow(hours)).toEqual({ hours: [16], label: `4${NB}PM` })
  })

  it('names a window only within one half of the day', () => {
    const hours = Array(24).fill(0)
    hours[10] = hours[11] = 2 // ends at noon: "10 AM–12 PM" is too long for the middle
    expect(peakWindow(hours).label).toBe(`10${NB}AM`)
    expect(peakWindow(hours, false).label).toBe('10–12')
    hours[10] = hours[11] = 0
    hours[0] = hours[1] = 2
    expect(peakWindow(hours)).toEqual({ hours: [0, 1], label: `12–2${NB}AM` })
  })

  it('measures angles from the top, clockwise', () => {
    expect(polar(100, 50, 0)).toEqual([100, 50])
    expect(polar(100, 50, 0.25)).toEqual([150, 100])
    expect(polar(100, 50, 0.5)).toEqual([100, 150])
  })

  it('draws a wedge per busy hour, the busiest reaching the rim', () => {
    const hours = Array(24).fill(0)
    hours[6] = 1
    hours[18] = 2
    const wedges = clockWedges(hours, { size: 200 })
    expect(wedges).toHaveLength(24)
    expect(wedges.filter((w) => w.d).map((w) => w.hour)).toEqual([6, 18])
    expect(wedges[18].share).toBe(1)
    expect(wedges[6].share).toBe(0.5)
    // 6 PM sits on the left of the face (three quarters of the way round), its outer arc at the rim.
    expect(wedges[18].d).toMatch(/A98 98 0 0 1/)
    expect(wedges[0].d).toBeNull()
    expect(clockWedges(Array(24).fill(0)).every((w) => w.d === null)).toBe(true)
  })

  it('picks out the busiest day of the week', () => {
    const rows = weekdayRows({ weekdays: [1, 3, 1, 5, 1, 4, 1], busiest_weekday: 'Thursday' })
    expect(rows.map((r) => r.short)).toEqual(['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'])
    expect(rows.filter((r) => r.busiest).map((r) => r.key)).toEqual(['Thursday'])
    expect(rows[3].share).toBe(1)
    expect(weekdayRows({ weekdays: Array(7).fill(0), busiest_weekday: null }).some((r) => r.busiest)).toBe(false)
  })
})

describe('the calendar', () => {
  it('steps a day by its count, up to four and more', () => {
    expect([0, 1, 2, 3, 4, 9].map(level)).toEqual([0, 1, 2, 3, 4, LEVELS])
    expect(level(undefined)).toBe(0)
  })

  it('names a date as written', () => {
    expect(dayLabel('2026-11-12')).toBe('Thu Nov 12')
    expect(dayLabel('2027-01-01')).toBe('Fri Jan 1')
  })

  it('lays a month out in weeks, Sunday first', () => {
    // November 2026 starts on a Sunday and has 30 days.
    const weeks = monthCells('2026-11', [{ date: '2026-11-12', count: 4 }, { date: '2026-11-21', count: 2 }])
    expect(weeks).toHaveLength(5)
    expect(weeks[0][0]).toEqual({ date: '2026-11-01', day: 1, count: 0, level: 0 })
    expect(weeks[1][4]).toEqual({ date: '2026-11-12', day: 12, count: 4, level: 4 })
    expect(weeks[2][6].level).toBe(2)
    expect(weeks[4].filter(Boolean).map((c) => c.day)).toEqual([29, 30])
    // December 2026 starts on a Tuesday: two blanks first.
    expect(monthCells('2026-12')[0].slice(0, 3)).toEqual([null, null, expect.objectContaining({ day: 1 })])
  })

  it('lays a year out in columns of weeks, with its months over them', () => {
    const { columns, months } = yearWeeks(2026, [{ date: '2026-03-14', count: 1 }])
    // 2026 starts on a Thursday: four blanks, then 365 days.
    expect(columns[0].slice(0, 5)).toEqual([null, null, null, null, expect.objectContaining({ date: '2026-01-01' })])
    expect(columns.every((c) => c.length === 7)).toBe(true)
    expect(columns.flat().filter(Boolean)).toHaveLength(365)
    expect(columns).toHaveLength(53)
    expect(months[0]).toEqual({ label: 'Jan', column: 0 })
    expect(months).toHaveLength(12)
    expect(columns.flat().find((c) => c?.date === '2026-03-14').level).toBe(1)
  })

  it('says the streaks worth saying', () => {
    expect(calendarFacts(recapOf().calendar)).toEqual([
      '3 days in a row with an event', '4 weeks in a row', 'Busiest week: 6 events from Mon Nov 9',
    ])
    expect(calendarFacts({ active_days: 1, day_streak: 1, week_streak: 1, busiest_week: { start: '2026-11-09', count: 1 } })).toEqual([])
    // A year adds its busiest month, once there is more than one; the earlier wins a tie.
    const year = { active_days: 3, day_streak: 1, week_streak: 1, busiest_week: null }
    expect(calendarFacts({ ...year, days: [{ date: '2026-11-03', count: 2 }] }, 'year')).toEqual([])
    expect(calendarFacts({
      ...year,
      days: [{ date: '2026-03-02', count: 1 }, { date: '2026-11-03', count: 2 }, { date: '2026-11-20', count: 1 }, { date: '2026-12-01', count: 0 }],
    }, 'year')).toEqual(['Busiest month: November, 3 events'])
    expect(calendarFacts({ ...year, days: [{ date: '2026-03-02', count: 1 }, { date: '2026-04-02', count: 1 }] }, 'year'))
      .toEqual(['Busiest month: March, 1 event'])
  })
})

describe('the map', () => {
  it('knows which events it can pin', () => {
    expect(isMapped(HFA)).toBe(true)
    expect(isMapped({ location_lat: null, location_lng: -71 })).toBe(false)
    expect(isMapped(undefined)).toBe(false)
  })

  it('flies from place to place in the order they went, once per stop', () => {
    const events = [HFA, HFA, SEC, { location_name: 'Online' }, HFA, BPL].map((p, i) => ({ id: i, ...p }))
    const { places, stops, hops } = journey(events)
    expect(places.map((p) => [p.name, p.count, p.order])).toEqual([
      ['Harvard Film Archive', 3, 0], ['Science and Engineering Complex', 1, 1], ['Boston Public Library', 1, 2],
    ])
    expect(stops.map((s) => s.name)).toEqual(['Harvard Film Archive', 'Science and Engineering Complex', 'Harvard Film Archive', 'Boston Public Library'])
    expect(hops).toHaveLength(3)
    expect(hops[1].from.name).toBe('Science and Engineering Complex')
    expect(journey([]).hops).toEqual([])
  })

  it('bows each hop to the left of the way it flies, ends exact', () => {
    const a = [42.37, -71.12]
    const b = [42.37, -71.10] // due east
    const points = arcPoints(a, b, { steps: 10 })
    expect(points).toHaveLength(11)
    expect(points[0]).toEqual(a)
    expect(points[10][0]).toBeCloseTo(b[0], 10)
    expect(points[10][1]).toBeCloseTo(b[1], 10)
    // Flying east, left is north: the middle of the curve is north of the straight line.
    expect(points[5][0]).toBeGreaterThan(42.37)
    expect(arcPoints(a, a)).toEqual([a])
  })
})

describe('the list of events', () => {
  it('says when, with the time only for a timed event', () => {
    const start = new Date(2026, 10, 12, 19, 0).toISOString()
    expect(pastWhen({ start_time: start, timed: true }, { hour12: true })).toBe('Thu Nov 12 · 7 PM')
    expect(pastWhen({ start_time: start, timed: false })).toBe('Thu Nov 12')
  })
})
