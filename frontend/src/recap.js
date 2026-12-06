// The recap's rules (pages/Recap.jsx and components/recap/), kept out of React so they
// can be tested: which story slides a recap has, what each one says, and the geometry of
// its pictures (the clock's wedges, the calendar's cells, the map's flight path).
//
// The numbers come from GET /me/recap (backend/app/recap.py), which works them out in
// New York time: the calendar's dates and the clock's hours are New York's, whatever the
// viewer's own zone. Nothing here recounts them; it only decides how to show them.
import { clockTime } from './format.js'

// -- the story ----------------------------------------------------------------------------

/** How long a story slide stays up before the next one, in ms. Slides with more to take
 *  in (the map's flight, the badge grid, the picks) stay longer. */
export const SLIDE_MS = 6500
export const SLIDE_MS_LONG = 9500
const LONG_SCENES = new Set(['map', 'badges', 'next'])
export const slideMs = (scene) => (LONG_SCENES.has(scene) ? SLIDE_MS_LONG : SLIDE_MS)

/**
 * The story's slides, in order, for a recap: each one only when it has something to
 * say (no map without a mapped place, no friends slide without a friend there). A
 * period with no events gets a short story that points at what to do next.
 */
export function storyScenes(recap) {
  if (!recap) return []
  const t = recap.totals
  if (!t.went) return ['cover', 'bird', 'next']
  return [
    'cover',
    'count',
    t.seen > 0 && 'funnel',
    recap.places.length > 0 && 'map',
    recap.categories.length > 0 && 'topics',
    recap.rhythm.timed > 0 && 'rhythm',
    'calendar',
    recap.friends.length > 0 && 'friends',
    'bird',
    'badges',
    'next',
  ].filter(Boolean)
}

// -- words --------------------------------------------------------------------------------

const NUMBER = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 })
/** 1234 -> "1,234"; 1.5 -> "1.5". */
export const formatNumber = (n) => NUMBER.format(n ?? 0)

/** "1 event", "16 events", "1.5 hours". */
export function plural(n, one, many = `${one}s`) {
  return `${formatNumber(n)} ${n === 1 ? one : many}`
}

/** The big number's comparison with the period before: "4 more than October.", or null
 *  when neither had an event. */
export function changeLine({ totals, previous }) {
  const went = totals.went
  if (!previous || (!went && !previous.went)) return null
  if (!previous.went) return `Up from none in ${previous.name}.`
  const diff = went - previous.went
  if (diff > 0) return `${formatNumber(diff)} more than ${previous.name}.`
  if (diff < 0) return `${formatNumber(-diff)} fewer than ${previous.name}.`
  return `The same as ${previous.name}.`
}

/** "More events than 95% of students on Yardbird.", only when it flatters: the recap is
 *  there to make the next month look worth it, and a low rank says the opposite. */
export function rankLine(rank) {
  if (!rank || rank.percentile < 50) return null
  return `More events than ${rank.percentile}% of students on Yardbird.`
}

/** From what crossed their screen to what they went to, on one scale (every row counts
 *  events, so the bars compare honestly). */
export function funnelRows(totals) {
  const rows = [
    { key: 'seen', label: 'On your screen', value: totals.seen },
    { key: 'hearts', label: 'Hearted', value: totals.hearts },
    { key: 'went', label: 'Went to', value: totals.went },
  ]
  const max = Math.max(1, ...rows.map((r) => r.value))
  return rows.map((r) => ({ ...r, share: r.value / max }))
}

/** "You went to about 1 in every 12 events you saw.", or null when that is no news. */
export function choosyLine(totals) {
  if (!totals.went || totals.seen < totals.went * 2) return null
  return `You went to about 1 in every ${Math.round(totals.seen / totals.went)} events you saw.`
}

/** The categories as bars against the biggest, the first one picked out. */
export function topicRows(categories, limit = 5) {
  const max = Math.max(1, ...categories.map((c) => c.count))
  return categories.slice(0, limit).map((c, i) => ({ ...c, share: c.count / max, top: i === 0 }))
}

/** What a share of the summary card says, for the system share sheet or the clipboard. */
export function shareText(recap) {
  const t = recap.totals
  const parts = [plural(t.went, 'event'), t.places > 0 && plural(t.places, 'place'), t.hours > 0 && plural(t.hours, 'hour')]
  const bird = recap.persona && !['egg', 'hatchling'].includes(recap.persona.key)
    ? ` My bird: ${recap.persona.name.replace(/^The /, 'the ')} ${recap.persona.emoji}`
    : ''
  return `My ${recap.period.label} on Yardbird: ${parts.filter(Boolean).join(', ')}.${bird}`
}

// -- the period picker --------------------------------------------------------------------

/** The picker's options: every month on offer, then the years; a period still under way
 *  says "so far". */
export function periodOptions(periods = []) {
  return periods.map((p) => ({
    value: p.key,
    kind: p.kind,
    label: p.complete ? p.label : `${p.label} so far`,
    detail: p.went ? plural(p.went, 'event') : 'No events',
  }))
}

const pad = (n) => String(n).padStart(2, '0')

/** "2026-11" -> "2026-12"; "2026-12" -> "2027-01". */
export function nextMonthKey(key) {
  const [y, m] = key.split('-').map(Number)
  return m === 12 ? `${y + 1}-01` : `${y}-${pad(m + 1)}`
}

/** The month before the one `now` is in, as "YYYY-MM": the recap that is ready. */
export function lastMonthKey(now = new Date()) {
  const y = now.getFullYear()
  const m = now.getMonth() // 0-based: this month's index is last month's number
  return m === 0 ? `${y - 1}-12` : `${y}-${pad(m)}`
}

// The last recap period this browser opened, so Saved's "recap is ready" note stops once
// last month's has been seen.
export const SEEN_KEY = 'yardbird.recapSeen'

/** The period key last opened here, or null (none yet, or no storage). */
export function readSeen(storage = globalThis.localStorage) {
  try {
    return storage?.getItem(SEEN_KEY) ?? null
  } catch {
    return null
  }
}

/** Remember that `key`'s recap was opened. Private browsing without storage simply shows
 *  the note again. */
export function markSeen(key, storage = globalThis.localStorage) {
  try {
    storage?.setItem(SEEN_KEY, key)
  } catch {
    // No storage: nothing to remember with.
  }
}

/** Days into a month during which last month's recap counts as new. */
export const NEW_FOR_DAYS = 7

/** True while last month's recap is new to this user: the first week of a month, until
 *  they open it (`seen`, the last period key they opened). */
export function recapIsNew(now = new Date(), seen = null) {
  return now.getDate() <= NEW_FOR_DAYS && seen !== lastMonthKey(now)
}

/**
 * Up next, on the recap of the month that just ended: beating it in the month under way.
 * { key, name, went (so far), goal, planned (Going plans in the next 30 days) }, or null
 * for a year, a month still under way, or an older month.
 */
export function monthGoal({ period, periods, next }) {
  if (period.kind !== 'month' || !period.complete) return null
  const current = periods.find((p) => p.kind === 'month' && !p.complete && p.key === nextMonthKey(period.key))
  if (!current) return null
  return { key: current.key, name: current.label.split(' ')[0], went: current.went, goal: next.goal, planned: next.planned }
}

/** The goal bar's three parts, as shares of the bar: done, planned on top of it, and the
 *  rest. The bar is as long as the goal, or as what is done and planned when that passes it. */
export function goalParts({ went, planned, goal }) {
  const total = Math.max(goal, went + planned, 1)
  return { done: went / total, planned: planned / total, mark: goal / total, reached: went >= goal }
}

// -- the clock ----------------------------------------------------------------------------

const NBSP = ' '

/** "4 PM", "12 AM", or "16:00" on a 24-hour clock. */
export function hourLabel(hour, hour12 = true) {
  if (!hour12) return `${pad(hour)}:00`
  return `${hour % 12 || 12}${NBSP}${hour < 12 ? 'AM' : 'PM'}`
}

/**
 * The busiest stretch of the day, named for the middle of the clock, or null with no timed
 * events. Hours tied for the most starts that run on from each other read as one window
 * ("4–7 PM": starts from 4 PM up to 7), so a three-way tie is not shown as its first hour
 * alone; any other tie names its earliest hour. A window across noon or midnight ("11 AM–
 * 2 PM") would not fit in the middle, so it falls back to the earliest hour too.
 * `hours` holds the hours the label names, the wedges to pick out.
 */
export function peakWindow(hours, hour12 = true) {
  const max = Math.max(0, ...hours)
  if (!max) return null
  const tied = hours.flatMap((n, hour) => (n === max ? [hour] : []))
  const from = tied[0]
  const to = tied[tied.length - 1] + 1
  const half = (hour) => ((hour % 24) < 12 ? 'AM' : 'PM')
  const window = tied.length > 1 && to - from === tied.length && (!hour12 || half(from) === half(to))
  if (!window) return { hours: [from], label: hourLabel(from, hour12) }
  const label = hour12 ? `${from % 12 || 12}–${to % 12 || 12}${NBSP}${half(to)}` : `${pad(from)}–${pad(to)}`
  return { hours: tied, label }
}

const TURN = Math.PI * 2
const round2 = (n) => Math.round(n * 100) / 100

/** A point `turn` of the way round a circle of radius r centred on (c, c), clockwise from
 *  the top. */
export function polar(c, r, turn) {
  const a = turn * TURN
  return [round2(c + r * Math.sin(a)), round2(c - r * Math.cos(a))]
}

/**
 * The 24-hour clock's wedges: midnight at the top, noon at the bottom, one slot per hour,
 * each wedge reaching out from the inner ring as far as its hour's share of the busiest
 * hour. An hour with no event keeps its slot and draws nothing (`d` null).
 */
export function clockWedges(hours, { size = 240, inner = 0.34, gap = 0.006 } = {}) {
  const c = size / 2
  const r0 = c * inner
  const r1 = c * 0.98
  const max = Math.max(0, ...hours)
  return hours.map((count, hour) => {
    if (!count || !max) return { hour, count, d: null, share: 0 }
    const r = round2(r0 + (r1 - r0) * (count / max))
    const from = hour / 24 + gap
    const to = (hour + 1) / 24 - gap
    const [x0, y0] = polar(c, r0, from)
    const [x1, y1] = polar(c, r, from)
    const [x2, y2] = polar(c, r, to)
    const [x3, y3] = polar(c, r0, to)
    const d = `M${x0} ${y0}L${x1} ${y1}A${r} ${r} 0 0 1 ${x2} ${y2}L${x3} ${y3}A${round2(r0)} ${round2(r0)} 0 0 0 ${x0} ${y0}Z`
    return { hour, count, d, share: count / max }
  })
}

// -- the week -----------------------------------------------------------------------------

/** The backend's weekday order (Python's date.weekday(): Monday first). */
export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

/** The days of the week as bars against the busiest, which is picked out. */
export function weekdayRows(rhythm) {
  const max = Math.max(1, ...rhythm.weekdays)
  return rhythm.weekdays.map((count, i) => ({
    key: WEEKDAYS[i],
    short: WEEKDAYS[i].slice(0, 3),
    count,
    share: count / max,
    busiest: count > 0 && WEEKDAYS[i] === rhythm.busiest_weekday,
  }))
}

// -- the calendar -------------------------------------------------------------------------

/** The darkest step of the calendar's color ramp: 4 or more events in a day. */
export const LEVELS = 4
/** A day's step on the ramp: 0 for none, then one step per event up to LEVELS. Fixed
 *  steps rather than a share of the busiest day, so a 2 looks the same in every month. */
export const level = (count) => Math.max(0, Math.min(LEVELS, Math.floor(count || 0)))

const DAY_MS = 24 * 60 * 60 * 1000
const MONTH_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const WEEKDAY_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

/** "2026-11-12" -> "Thu Nov 12": a calendar date, read as written (no time zone). */
export function dayLabel(date) {
  const [y, m, d] = date.split('-').map(Number)
  const day = new Date(Date.UTC(y, m - 1, d))
  return `${WEEKDAY_SHORT[day.getUTCDay()]} ${MONTH_SHORT[m - 1]} ${d}`
}

/**
 * A month ("2026-11") as the calendar draws it: weeks, Sunday first, each cell
 * { date, day, count, level }, or null outside the month. `days` are the recap's
 * calendar days ({ date, count }).
 */
export function monthCells(key, days = []) {
  const [y, m] = key.split('-').map(Number)
  const counts = new Map(days.map((d) => [d.date, d.count]))
  const lead = new Date(Date.UTC(y, m - 1, 1)).getUTCDay()
  const length = new Date(Date.UTC(y, m, 0)).getUTCDate()
  const cells = Array(lead).fill(null)
  for (let day = 1; day <= length; day += 1) {
    const date = `${y}-${pad(m)}-${pad(day)}`
    const count = counts.get(date) ?? 0
    cells.push({ date, day, count, level: level(count) })
  }
  while (cells.length % 7) cells.push(null)
  return Array.from({ length: cells.length / 7 }, (_, w) => cells.slice(w * 7, w * 7 + 7))
}

/**
 * A year as columns of weeks, Sunday on top: GitHub's contribution grid. Each column has
 * 7 cells ({ date, count, level }, null outside the year); `months` says which column
 * each month's label sits over (the one holding its 1st).
 */
export function yearWeeks(y, days = []) {
  const counts = new Map(days.map((d) => [d.date, d.count]))
  const start = Date.UTC(y, 0, 1)
  const end = Date.UTC(y + 1, 0, 1)
  const columns = []
  const months = []
  let column = Array(new Date(start).getUTCDay()).fill(null)
  for (let t = start; t < end; t += DAY_MS) {
    const day = new Date(t)
    if (day.getUTCDate() === 1) months.push({ label: MONTH_SHORT[day.getUTCMonth()], column: columns.length })
    const date = day.toISOString().slice(0, 10)
    const count = counts.get(date) ?? 0
    column.push({ date, count, level: level(count) })
    if (column.length === 7) {
      columns.push(column)
      column = []
    }
  }
  if (column.length) columns.push([...column, ...Array(7 - column.length).fill(null)])
  return { columns, months }
}

/** The calendar's highlights, as short lines: streaks of days and of weeks, the busiest
 *  week. Only the ones worth saying (a streak of one day is not). */
export function calendarFacts(calendar, kind = 'month') {
  const facts = []
  if (calendar.day_streak >= 2) facts.push(`${calendar.day_streak} days in a row with an event`)
  if (calendar.week_streak >= 2) facts.push(`${calendar.week_streak} weeks in a row`)
  if (calendar.busiest_week && calendar.busiest_week.count >= 2) {
    facts.push(`Busiest week: ${plural(calendar.busiest_week.count, 'event')} from ${dayLabel(calendar.busiest_week.start)}`)
  }
  // A year's busiest month, once there are events in more than one (the headline above the
  // calendar already says how many days out).
  if (kind === 'year') {
    const months = new Map()
    for (const { date, count } of calendar.days ?? []) {
      if (count) months.set(date.slice(0, 7), (months.get(date.slice(0, 7)) ?? 0) + count)
    }
    if (months.size >= 2) {
      const [key, count] = [...months].reduce((best, entry) => (entry[1] > best[1] ? entry : best))
      facts.push(`Busiest month: ${MONTH_LONG[Number(key.slice(5)) - 1]}, ${plural(count, 'event')}`)
    }
  }
  return facts
}

const MONTH_LONG = [
  'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December',
]

// -- the map ------------------------------------------------------------------------------

/** True when an event's place has coordinates (PlaceMap's hasCoordinates, for RecapEvents). */
export const isMapped = (event) => Number.isFinite(event?.location_lat) && Number.isFinite(event?.location_lng)
// To about 10 m, as the backend groups places.
const placeKey = (event) => `${event.location_lat.toFixed(4)},${event.location_lng.toFixed(4)}`

/**
 * The flight path: each mapped place once, in the order first visited, with its visits;
 * the stops in the order the events happened (two events in a row at one place are one
 * stop); and the hops between stops.
 */
export function journey(events = []) {
  const places = new Map()
  const stops = []
  for (const event of events) {
    if (!isMapped(event)) continue
    const key = placeKey(event)
    let place = places.get(key)
    if (!place) {
      place = {
        key,
        lat: event.location_lat,
        lng: event.location_lng,
        name: event.location_name || 'A place on campus',
        count: 0,
        order: places.size,
        events: [],
      }
      places.set(key, place)
    }
    place.count += 1
    place.events.push(event)
    if (stops[stops.length - 1] !== place) stops.push(place)
  }
  const hops = stops.slice(1).map((to, i) => ({ from: stops[i], to }))
  return { places: [...places.values()], stops, hops }
}

/**
 * The points of a curved hop from `a` to `b` ([lat, lng]): a quadratic curve bowed to the
 * left of the direction of travel by `bend` of the hop's length, worked out in a local
 * flat projection (longitude scaled by the cosine of the latitude) so the bow is round.
 */
export function arcPoints(a, b, { bend = 0.2, steps = 24 } = {}) {
  if (a[0] === b[0] && a[1] === b[1]) return [a]
  const k = Math.cos((((a[0] + b[0]) / 2) * Math.PI) / 180)
  const [ax, ay, bx, by] = [a[1] * k, a[0], b[1] * k, b[0]]
  const cx = (ax + bx) / 2 - (by - ay) * bend
  const cy = (ay + by) / 2 + (bx - ax) * bend
  const points = []
  for (let i = 0; i <= steps; i += 1) {
    const t = i / steps
    const u = 1 - t
    const x = u * u * ax + 2 * u * t * cx + t * t * bx
    const y = u * u * ay + 2 * u * t * cy + t * t * by
    points.push([y, x / k])
  }
  return points
}

// -- the list of events -------------------------------------------------------------------

/** "Thu Nov 12 · 7 PM" for an event they went to, in the viewer's time; the date alone
 *  for one that ran all day. */
export function pastWhen(event, { hour12 } = {}) {
  const start = new Date(event.start_time)
  const date = `${WEEKDAY_SHORT[start.getDay()]} ${MONTH_SHORT[start.getMonth()]} ${start.getDate()}`
  return event.timed ? `${date} · ${clockTime(start, hour12 === undefined ? undefined : { hour12 })}` : date
}
