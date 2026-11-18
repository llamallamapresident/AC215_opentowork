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
  harvard_radcliffe: 'Radcliffe Institute',
  harvard_bkc: 'Berkman Klein Center',
  harvard_hdsi: 'Harvard Data Science Initiative',
  harvard_salata: 'Salata Institute',
  harvard_countway: 'Countway Library',
  harvard_jchs: 'Joint Center for Housing Studies',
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

export const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate())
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

/** True for exhibitions, festivals, conferences: events that span several days (eventSpan). */
export const isMultiDay = (event) => eventSpan(event).multiDay

/** True when the event runs on any part of the given day, in the viewer's time zone. */
export function runsOn(event, day) {
  const span = eventSpan(event)
  const d = startOfDay(day)
  return startOfDay(span.start) <= d && d <= startOfDay(span.last)
}

/**
 * Multi-day events split for their own view: `now` are already running, the soonest to
 * end first; `upcoming` have not started, the soonest to start first.
 */
export function splitByRunning(events, now = new Date()) {
  const running = []
  const upcoming = []
  for (const event of events) (new Date(event.start_time) <= now ? running : upcoming).push(event)
  running.sort((a, b) => eventSpan(a).last - eventSpan(b).last)
  upcoming.sort((a, b) => new Date(a.start_time) - new Date(b.start_time))
  return { running, upcoming }
}

/** "until Sun, Mar 21" or "Sat, Oct 24 – Sun, Oct 25": a multi-day event's dates, for short lists. */
export function formatRange(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.start <= now) return `until ${shortDate(span.last)}`
  return `${shortDate(span.start)} – ${shortDate(span.last)}`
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

/** '2026-10-15': a day in the viewer's time zone, as the By date view names its days. */
export const dayKey = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/**
 * The weeks of a month for a calendar, Sunday first: [[null, null, Date, ...], ...].
 * Cells outside the month are null.
 */
export function monthGrid(year, month) {
  const first = new Date(year, month, 1)
  const days = new Date(year, month + 1, 0).getDate()
  const cells = [...Array(first.getDay()).fill(null), ...Array.from({ length: days }, (_, i) => new Date(year, month, i + 1))]
  while (cells.length % 7) cells.push(null)
  return Array.from({ length: cells.length / 7 }, (_, w) => cells.slice(w * 7, w * 7 + 7))
}

/**
 * Where "jump to this day" should land in the By date view: the key of the day's group,
 * or of the next day that has events when it has none. Today also finds the "Happening
 * now" group when there is no group for today itself. Null when nothing is on or after it.
 */
export function jumpTarget(groups, key) {
  const exact = groups.find((g) => g.key === key)
  if (exact) return exact.key
  const today = dayKey(new Date())
  if (key <= today && groups.some((g) => g.key === 'now')) return 'now'
  return groups.find((g) => g.key !== 'now' && g.key > key)?.key ?? null
}

/**
 * Events grouped into days for the "By date" view, soonest first:
 *   [{ key, day, title, subtitle, events }]
 * `day` is the group's date at midnight; for "Happening now" it is today.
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
      return { key, day: key === 'now' ? today : day, title, subtitle, events: [...list].sort(byStart) }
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

// A place that is a meeting link, not a venue ("Zoom", "harvard.zoom.us/j/…").
const ONLINE_PLACE = /^(online|virtual|zoom|webinar|livestream)\b|zoom\.us|teams\.microsoft|^https?:/i
const UNKNOWN_PLACE = /^(tba|tbd|to be (announced|determined))\b/i

/**
 * Where the event is, ready to show as a link: { name, address, href, online }, or null
 * when the event says nothing about its place. A venue opens in Google Maps, by its
 * address when there is one, otherwise by its name near Harvard (every source is a
 * Harvard calendar, and "Malkin Penthouse" alone finds nothing). An online event shows
 * as "Online" and links to its page, where the join details are.
 */
export function eventPlace(event) {
  const name = event.location_name?.trim() || null
  const address = event.location_address?.trim() || null
  const tags = event.tags ?? []
  const online = (tags.includes('virtual') && !tags.includes('hybrid')) || (name && ONLINE_PLACE.test(name) && !address)
  if (online) return { name: 'Online', address: null, href: event.source_url ?? null, online: true }
  if (!name && !address) return null
  if (name && UNKNOWN_PLACE.test(name) && !address) return { name, address: null, href: null, online: false }
  const query = address ? [name, address].filter(Boolean).join(', ') : `${name}, Harvard University, Cambridge, MA`
  return { name: name ?? address, address: name ? address : null, href: mapsUrl(query), online: false }
}

// --- Adding an event to the viewer's calendar ----------------------------------------
// Three ways, because people keep different calendars: Google and Outlook by link, and
// anything else (Apple Calendar on iPhone and Mac, Outlook desktop) by an .ics file.
// All three agree on the times: an all-day event is whole dates (end exclusive, the
// iCalendar convention), and a timed event without an end lasts one hour.

const HOUR_MS = 60 * 60 * 1000
const compactDate = (d) => dayKey(d).replace(/-/g, '') // 20261013
const utcStamp = (d) => d.toISOString().replace(/[-:]|\.\d{3}/g, '') // 20261014T150000Z

/** { allDay, start, end } as Dates. For all-day events, start and end are local midnights, end exclusive. */
function calendarTimes(event) {
  const span = eventSpan(event)
  if (span.allDay) {
    const first = startOfDay(span.start)
    const afterLast = startOfDay(span.last)
    afterLast.setDate(afterLast.getDate() + 1)
    return { allDay: true, start: first, end: afterLast }
  }
  return { allDay: false, start: span.start, end: span.end ?? new Date(span.start.getTime() + HOUR_MS) }
}

const placeOf = (event) => [event.location_name, event.location_address].filter(Boolean).join(', ')

/** The description plus a link back to the listing, for the calendar entry's notes. */
function notesOf(event) {
  return [event.description, event.source_url].filter(Boolean).join('\n\n')
}

/** A Google Calendar "add event" link built from the card. */
export function googleCalendarUrl(event) {
  const t = calendarTimes(event)
  const stamp = t.allDay ? compactDate : utcStamp
  const params = new URLSearchParams({
    action: 'TEMPLATE',
    text: event.title,
    dates: `${stamp(t.start)}/${stamp(t.end)}`,
    details: notesOf(event),
    location: placeOf(event),
  })
  return `https://calendar.google.com/calendar/render?${params}`
}

/**
 * An Outlook "new event" link. outlook.office.com is Microsoft 365, which is what
 * university accounts (Harvard's included) use; personal outlook.com calendars can import
 * the .ics file instead.
 */
export function outlookCalendarUrl(event) {
  const t = calendarTimes(event)
  const params = new URLSearchParams({
    path: '/calendar/action/compose',
    rru: 'addevent',
    subject: event.title,
    startdt: t.allDay ? dayKey(t.start) : t.start.toISOString(),
    enddt: t.allDay ? dayKey(t.end) : t.end.toISOString(),
    body: notesOf(event),
    location: placeOf(event),
  })
  if (t.allDay) params.set('allday', 'true')
  return `https://outlook.office.com/calendar/0/deeplink/compose?${params}`
}

// iCalendar text values escape backslash, semicolon, comma and newlines (RFC 5545 3.3.11).
const icsText = (value) => value.replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n')

// Lines longer than 75 octets are folded: a line break, then a space. Folding at 60
// characters keeps every line under the limit even when it holds multi-byte characters.
function foldLine(line) {
  const parts = []
  for (let i = 0; i < line.length; i += 60) parts.push(line.slice(i, i + 60))
  return parts.join('\r\n ')
}

/** The event as an .ics file's text, for Apple Calendar and anything else that imports one. */
export function icsContent(event, now = new Date()) {
  const t = calendarTimes(event)
  const when = (name, d) => (t.allDay ? `${name};VALUE=DATE:${compactDate(d)}` : `${name}:${utcStamp(d)}`)
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//Yardbird//Events//EN',
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
    'BEGIN:VEVENT',
    `UID:yardbird-event-${event.id}@yardbird`,
    `DTSTAMP:${utcStamp(now)}`,
    when('DTSTART', t.start),
    when('DTEND', t.end),
    `SUMMARY:${icsText(event.title)}`,
  ]
  const notes = notesOf(event)
  if (notes) lines.push(`DESCRIPTION:${icsText(notes)}`)
  const place = placeOf(event)
  if (place) lines.push(`LOCATION:${icsText(place)}`)
  if (event.source_url) lines.push(`URL:${event.source_url}`)
  lines.push('END:VEVENT', 'END:VCALENDAR')
  return lines.map(foldLine).join('\r\n') + '\r\n'
}

/** A link that downloads the .ics file; on iPhone, Safari offers to add it to Calendar. */
export function icsDataUrl(event) {
  return `data:text/calendar;charset=utf-8,${encodeURIComponent(icsContent(event))}`
}

/** "fall-career-fair.ics": a readable file name for the download. */
export function icsFileName(event) {
  const slug = event.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60)
  return `${slug || 'event'}.ics`
}

/** "Wed, Oct 14 · 11:00 AM", in the viewer's time zone. The admin tables use it. */
export function formatDateLine(iso) {
  const d = new Date(iso)
  const date = d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
  const time = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  return `${date} · ${time}`
}

/**
 * The day as event apps say it: "Today", "Tomorrow", the bare weekday within the
 * next six days ("Friday"), then "Fri, Nov 13" (with the year only when it is not
 * this year). Compared on calendar days in the viewer's time zone.
 */
export function relativeDay(iso, now = new Date()) {
  const d = new Date(iso)
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const that = new Date(d.getFullYear(), d.getMonth(), d.getDate())
  const diff = Math.round((that - today) / 86_400_000)
  if (diff === 0) return 'Today'
  if (diff === 1) return 'Tomorrow'
  if (diff > 1 && diff <= 6) return d.toLocaleDateString(undefined, { weekday: 'long' })
  const opts = { weekday: 'short', month: 'short', day: 'numeric' }
  if (d.getFullYear() !== now.getFullYear()) opts.year = 'numeric'
  return d.toLocaleDateString(undefined, opts)
}

/** Whether the viewer's locale tells time with AM/PM (true) or on a 24-hour clock. */
export const usesTwelveHours = () =>
  new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions().hour12 !== false

/**
 * "12–1 PM", "7:30–9 PM", "9 AM–2 PM", or "7 PM" with no end: minutes only when
 * they are not :00, the meridiem once when both ends share it. On a 24-hour
 * locale it is "14:00–16:00" instead, as the viewer expects.
 */
export function compactTimeRange(startIso, endIso, { hour12 = usesTwelveHours() } = {}) {
  if (!hour12) {
    const hm = (d) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
    const s = hm(new Date(startIso))
    return endIso ? `${s}–${hm(new Date(endIso))}` : s
  }
  const part = (d) => {
    const h = d.getHours()
    const m = d.getMinutes()
    const hour = h % 12 || 12
    return { text: m ? `${hour}:${String(m).padStart(2, '0')}` : `${hour}`, half: h >= 12 ? 'PM' : 'AM' }
  }
  const s = part(new Date(startIso))
  if (!endIso) return `${s.text} ${s.half}`
  const e = part(new Date(endIso))
  return s.half === e.half ? `${s.text}–${e.text} ${s.half}` : `${s.text} ${s.half}–${e.text} ${e.half}`
}

/** The deck's date block: a calendar tile plus "Friday · 12–1 PM" (or "· All day"). */
export function deckWhen(event, now = new Date(), opts = {}) {
  const span = eventSpan(event)
  const tile = monthDay(event.start_time)
  if (span.multiDay) return { tile, line: formatWhen(event, now) }
  if (span.allDay) return { tile, line: `${relativeDay(event.start_time, now)} · All day` }
  return { tile, line: `${relativeDay(event.start_time, now)} · ${compactTimeRange(event.start_time, event.end_time, opts)}` }
}
