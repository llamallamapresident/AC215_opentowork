// Small pure helpers for turning EventCard fields into text. No React, no API.

// Readable names for the extractor's sources (contracts/fixtures/targets.json). Title-casing
// the id gets these wrong: harvard_seas would read "Harvard Seas".
const SOURCE_NAMES = {
  harvard_seas: 'Harvard SEAS',
  harvard_hbs: 'Harvard Business School',
  harvard_gazette: 'Harvard Gazette',
  harvard_library: 'Harvard Library',
  harvard_ocs: 'Harvard Career Services',
  harvard_hks: 'Harvard Kennedy School',
  harvard_ilab: 'Harvard Innovation Labs',
}

/** 'harvard_seas' -> 'Harvard SEAS'; unknown ids are title-cased: 'career_center' -> 'Career Center'. */
export function prettySourceId(sourceId) {
  return (
    SOURCE_NAMES[sourceId] ??
    sourceId
      .split('_')
      .map((word) => word[0].toUpperCase() + word.slice(1))
      .join(' ')
  )
}

/** 'free-food' -> 'free food', for tag chips. */
export function prettyTag(tag) {
  return tag.replace(/-/g, ' ')
}

/** 'https://www.hks.harvard.edu/events/x' -> 'hks.harvard.edu'. */
export function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

// --- When an event happens ---------------------------------------------------------

const DAY_MS = 24 * 60 * 60 * 1000
// Shorter than this is one long day or an overnight event, not a multi-day one.
const MULTI_DAY_MIN_MS = 20 * 60 * 60 * 1000

const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate())
const isMidnight = (d) => d.getHours() === 0 && d.getMinutes() === 0 && d.getSeconds() === 0
const shortDate = (d) => d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
const clock = (d) => d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })

/** "Friday, May 15", with the year added when the range crosses into another one. */
function longDate(d, withYear = false) {
  return d.toLocaleDateString(undefined, {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    ...(withYear ? { year: 'numeric' } : {}),
  })
}

/**
 * How an event sits in time, in the viewer's time zone.
 *
 * An end at exactly midnight is exclusive (the iCalendar convention the Gazette uses for
 * all-day events): Oct 13 00:00 to Oct 17 00:00 is Oct 13 to 16, and Oct 15 00:00 to
 * Oct 16 00:00 is a single day. Multi-day means the last day is after the first and it
 * runs at least 20 hours, so an overnight party is not one. The extractor's
 * normalize.is_multi_day applies the same rule and tags those events `multi-day`.
 */
export function eventSpan(event) {
  const start = new Date(event.start_time)
  const end = event.end_time ? new Date(event.end_time) : null
  const tags = event.tags ?? []
  const allDay = tags.includes('all-day') || (isMidnight(start) && (!end || isMidnight(end)))
  const last = end ? (isMidnight(end) && end > start ? new Date(end.getTime() - 1) : end) : start
  // Round: a day that crosses a daylight saving change is 23 or 25 hours long.
  const days = Math.round((startOfDay(last) - startOfDay(start)) / DAY_MS) + 1
  const multiDay = Boolean(end) && end - start >= MULTI_DAY_MIN_MS && days > 1
  return { start, end, last, allDay, multiDay, days: multiDay ? days : 1 }
}

/** "4 days", "3 weeks", "About 10 months": how long a multi-day event runs. */
export function formatDuration(days) {
  if (days <= 13) return `${days} days`
  if (days <= 60) return `${Math.round(days / 7)} weeks`
  return `About ${Math.round(days / 30)} months`
}

/**
 * The date line on a tile. Always shows the end when there is one:
 *   "Thu, Oct 15 · 9:00 AM – 10:30 AM"   timed
 *   "Thu, Oct 15 · All day"              one whole day
 *   "Tue, Oct 13 – Fri, Oct 16"          several days
 *   "Ongoing · until Sun, Mar 21"        several days, already started
 */
export function formatWhen(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.multiDay) {
    if (span.start < now) return `Ongoing · until ${shortDate(span.last)}`
    return `${shortDate(span.start)} – ${shortDate(span.last)}`
  }
  if (span.allDay) return `${shortDate(span.start)} · All day`
  const time = span.end ? `${clock(span.start)} – ${clock(span.end)}` : clock(span.start)
  return `${shortDate(span.start)} · ${time}`
}

/** The panel's date block: { main, sub }. */
export function formatWhenLong(event) {
  const span = eventSpan(event)
  if (span.multiDay) {
    const crossesYear = span.start.getFullYear() !== span.last.getFullYear()
    const hours = span.allDay ? 'all day' : `starts ${clock(span.start)}, ends ${clock(span.end)}`
    return {
      main: `${longDate(span.start, crossesYear)} – ${longDate(span.last, crossesYear)}`,
      sub: `${formatDuration(span.days)} · ${hours}`,
    }
  }
  if (span.allDay) return { main: longDate(span.start), sub: 'All day' }
  return { main: longDate(span.start), sub: formatTimeRange(event.start_time, event.end_time) }
}

const dayKey = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/**
 * Events grouped into days for the "By date" view, soonest first:
 *   [{ key, title, subtitle, events }]
 * Events that began before today and are still listed (exhibitions, conference weeks)
 * go first under "Happening now", instead of under a day that has passed.
 */
export function groupByDay(events, now = new Date()) {
  const today = startOfDay(now)
  const groups = new Map()
  for (const event of events) {
    const start = new Date(event.start_time)
    const key = start < today ? 'now' : dayKey(start)
    if (!groups.has(key)) groups.set(key, { key, day: startOfDay(start), events: [] })
    groups.get(key).events.push(event)
  }
  const byStart = (a, b) => new Date(a.start_time) - new Date(b.start_time)
  return [...groups.values()]
    .sort((a, b) => (a.key === 'now' ? -1 : b.key === 'now' ? 1 : a.day - b.day))
    .map(({ key, day, events: list }) => {
      const offset = Math.round((day - today) / DAY_MS)
      let title = longDate(day)
      let subtitle = null
      if (key === 'now') [title, subtitle] = ['Happening now', 'Started earlier, still running']
      else if (offset === 0) [title, subtitle] = ['Today', longDate(day)]
      else if (offset === 1) [title, subtitle] = ['Tomorrow', longDate(day)]
      return { key, title, subtitle, events: [...list].sort(byStart) }
    })
}

/** "FC" for "Fall Career Fair": up to two initials, for the thumbnail fallback. */
export function initials(title) {
  return title
    .split(/\s+/)
    .filter((word) => /^[A-Za-z0-9]/.test(word))
    .slice(0, 2)
    .map((word) => word[0].toUpperCase())
    .join('')
}

/** "11:00 AM – 3:00 PM", or just the start when there is no end. */
export function formatTimeRange(startIso, endIso) {
  const opts = { hour: 'numeric', minute: '2-digit' }
  const start = new Date(startIso).toLocaleTimeString(undefined, opts)
  if (!endIso) return start
  return `${start} – ${new Date(endIso).toLocaleTimeString(undefined, opts)}`
}

/** { month: 'OCT', day: 14 } for the little calendar chip. */
export function monthDay(iso) {
  const d = new Date(iso)
  return { month: d.toLocaleDateString(undefined, { month: 'short' }).toUpperCase(), day: d.getDate() }
}

/** A Google Maps search for the place. */
export function mapsUrl(query) {
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`
}

/** A Google Calendar "add event" link built from the card. One hour long if no end time. */
export function calendarUrl(event) {
  const stamp = (iso) => new Date(iso).toISOString().replace(/[-:]|\.\d{3}/g, '') // 20261014T150000Z
  const end = event.end_time ?? new Date(new Date(event.start_time).getTime() + 60 * 60 * 1000).toISOString()
  const params = new URLSearchParams({
    action: 'TEMPLATE',
    text: event.title,
    dates: `${stamp(event.start_time)}/${stamp(end)}`,
    details: event.description ?? '',
    location: [event.location_name, event.location_address].filter(Boolean).join(', '),
  })
  return `https://calendar.google.com/calendar/render?${params}`
}
