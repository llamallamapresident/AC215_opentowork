// Small pure helpers for turning EventCard fields into text. No React, no API. The
// names of sources, categories and tags come from the contracts, the files the backend
// reads too, so a label reads the same on every page and in the recommender's reasons.
import taxonomy from '../../contracts/taxonomy.json'
import targets from '../../contracts/fixtures/targets.json'

// --- Names ---------------------------------------------------------------------------

// Each source's short `label` (contracts/fixtures/targets.json, the same names the
// backend's ranking.source_label gives). Title-casing the id gets these wrong:
// harvard_seas would read "Harvard Seas". Events an admin adds by hand are Yardbird's own.
const SOURCE_LABELS = {
  ...Object.fromEntries(targets.filter((target) => target.label).map((target) => [target.source_id, target.label])),
  manual: 'Yardbird',
}

const CATEGORY_LABELS = Object.fromEntries(taxonomy.categories.map((category) => [category.slug, category.label]))

// General tags and subcategories share one namespace in the taxonomy (no slug is both).
// The app says "Online" wherever an event has no room (place lines, filters, the quiz), so
// the taxonomy's "Virtual" label is shown as "Online" too.
const UI_TAG_LABELS = { virtual: 'Online' }

const TAG_LABELS = Object.fromEntries([
  ...taxonomy.general.map((tag) => [tag.slug, UI_TAG_LABELS[tag.slug] ?? tag.label]),
  ...taxonomy.categories.flatMap((category) => category.subcategories.map((sub) => [sub.slug, sub.label])),
])

const capitalize = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text)

/** 'harvard_seas' -> 'Harvard SEAS', 'manual' -> 'Yardbird'; an id with no label is
 *  title-cased: 'career_center' -> 'Career Center'. '' for no id. */
export function sourceLabel(sourceId) {
  if (!sourceId) return ''
  const id = String(sourceId)
  return (
    SOURCE_LABELS[id] ??
    id
      .split('_')
      .filter(Boolean)
      .map((word) => capitalize(word))
      .join(' ')
  )
}

/** The older name for sourceLabel, kept for the code that calls it. */
export function prettySourceId(sourceId) {
  return sourceLabel(sourceId)
}

/** 'arts' -> 'Arts & Culture': the taxonomy's name for a category. An unknown slug is
 *  made readable ('food-trucks' -> 'Food trucks'); '' for none. */
export function categoryLabel(slug) {
  if (!slug) return ''
  return CATEGORY_LABELS[slug] ?? capitalize(prettyTag(String(slug)))
}

/**
 * 'food-provided' -> 'Food provided', 'film-screening' -> 'Film': the taxonomy's name for
 * a general tag or a subcategory (a category slug gets its category name). Any other
 * term of the taste bag reads sensibly too: 'source:harvard_seas' -> 'Harvard SEAS', a
 * keyword or an extractor tag 'free-food' -> 'Free food'. '' for none.
 */
export function tagLabel(slug) {
  if (!slug) return ''
  const text = String(slug)
  if (text.startsWith('source:')) return sourceLabel(text.slice('source:'.length))
  return TAG_LABELS[text] ?? CATEGORY_LABELS[text] ?? capitalize(prettyTag(text))
}

const TAG_GROUP = Object.fromEntries(taxonomy.general.map((tag) => [tag.slug, tag.group]))

/** A general tag's display group in the taxonomy ('format', 'access', 'perks', 'audience'
 *  or 'timing'); null for anything else (a subcategory, a keyword). */
export function tagGroup(slug) {
  return TAG_GROUP[slug] ?? null
}

/** 'free-food' -> 'free food', for tag chips. */
export function prettyTag(tag) {
  return tag.replace(/-/g, ' ')
}

// '@maya': a username as every page shows one (Social, search, Settings).
const atName = (username) => `@${username}`

/**
 * Who of the user's friends is going, for a line under an event: "@maya going", "@maya
 * and @sam going", "@maya and 2 friends going" (the first name, then a count, so a
 * popular event never turns into a wall of usernames). Takes an EventCard (its
 * friends_going) or the list itself; '' when none of them is going.
 */
export function friendsGoingText(eventOrFriends) {
  const friends = Array.isArray(eventOrFriends) ? eventOrFriends : eventOrFriends?.friends_going
  const names = (friends ?? []).map((friend) => friend?.username).filter(Boolean).map(atName)
  if (names.length === 0) return ''
  if (names.length === 1) return `${names[0]} going`
  if (names.length === 2) return `${names[0]} and ${names[1]} going`
  return `${names[0]} and ${names.length - 1} friends going`
}

/** "AD" for alice_demo, "M" for maya: up to two initials for an avatar, splitting a
 *  username on underscores, dots, dashes and spaces. "?" when there is no name. */
export function userInitials(username) {
  const parts = String(username ?? '').split(/[\s_.-]+/).filter(Boolean)
  if (parts.length === 0) return '?'
  return parts
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('')
}

/**
 * The words for each decision, the same on every surface (spec 4.0): the button that
 * makes it (`action`) and the state once made (`state`). Keys are what decisionState
 * returns. The heart's `symbol` goes before its word on a button ("♥ Interested").
 */
export const DECISION_LABELS = Object.freeze({
  going: Object.freeze({ action: "I'll go", state: 'Going' }),
  interested: Object.freeze({ action: 'Maybe', state: 'Maybe' }),
  liked: Object.freeze({ action: 'Interested', state: 'Interested', symbol: '♥' }),
  dismissed: Object.freeze({ action: 'Not for me', state: 'Not for me' }),
})

/** Where the user stands on an event, as a DECISION_LABELS key: 'going', 'interested'
 *  (Maybe), 'liked' (the heart alone) or 'dismissed' (Not for me); null when undecided.
 *  An RSVP says more than the heart that comes with it, so it wins. */
export function decisionState(event) {
  if (!event) return null
  if (event.dismissed) return 'dismissed'
  if (event.rsvp_status === 'going') return 'going'
  if (event.rsvp_status === 'interested') return 'interested'
  if (event.liked) return 'liked'
  return null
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
// A span whose daily window (the end's clock time less the start's) is this short or
// shorter is a series of sessions, not one event running for days (eventSpan).
const SERIES_SESSION_MAX_MIN = 90
const minuteOfDay = (d) => d.getHours() * 60 + d.getMinutes()

export const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate())
const isMidnight = (d) => d.getHours() === 0 && d.getMinutes() === 0 && d.getSeconds() === 0
// 23:59, the other way some calendars write "until the end of the day".
const isEndOfDay = (d) => d.getHours() === 23 && d.getMinutes() === 59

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
 *
 * Listings are not always tidy: an end at or before the start (a calendar that repeats
 * the start) says nothing, so `end` is null then, and midnight to 23:59 is all day.
 *
 * A series of short sessions written as one span is not multi-day: the extractor's
 * dedupe.py merges a run of gallery talks (tagged `exhibition`) from the first talk's
 * start to the last one's end, and some calendars list a webinar series the same way.
 * Such a span passes the rule above, but each day's window, the end's clock time less
 * the start's, is short (Thu 12:30 to Wed 13:00 is 30 minutes a day, where an exhibition
 * open 10 to 5 is seven hours and one with no hours is whole days). So a timed span whose
 * daily window is over 0 and at most 90 minutes is `series`: one session (`end` is the
 * first session's end), with more dates `until` its last day (`last`), shown as
 * "Thu Nov 19 · 12:30–1 PM" and Recurring rather than "Multi-day · 2 weeks".
 * normalize.is_multi_day still tags it `multi-day`; nothing here reads that tag.
 */
export function eventSpan(event) {
  const start = new Date(event.start_time)
  const given = event.end_time ? new Date(event.end_time) : null
  let end = given && given > start ? given : null
  const tags = event.tags ?? []
  const allDay = tags.includes('all-day') || (isMidnight(start) && (!end || isMidnight(end) || isEndOfDay(end)))
  const last = end ? (isMidnight(end) && end > start ? new Date(end.getTime() - 1) : end) : start
  // Round: a day that crosses a daylight saving change is 23 or 25 hours long.
  const days = Math.round((startOfDay(last) - startOfDay(start)) / DAY_MS) + 1
  let multiDay = Boolean(end) && end - start >= MULTI_DAY_MIN_MS && days > 1
  let until = null
  if (multiDay && !allDay) {
    const window = minuteOfDay(end) - minuteOfDay(start)
    if (window > 0 && window <= SERIES_SESSION_MAX_MIN) {
      multiDay = false
      until = startOfDay(last)
      end = new Date(start.getTime() + window * 60_000)
    }
  }
  return { start, end, last, allDay, multiDay, series: until !== null, until, days: multiDay ? days : 1 }
}

/** True for a series of short sessions listed as one span (eventSpan `series`), or one
 *  the extractor collapsed to its next date (tagged `recurring`): more dates follow. */
export function isRecurring(event) {
  return eventSpan(event).series || (event.tags ?? []).includes('recurring')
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

/** "until Sun Mar 21" or "Sat Oct 24 – Sun Oct 25": a multi-day event's dates, for short lists. */
export function formatRange(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.start <= now) return `until ${dayName(span.last, now)}`
  return `${dayName(span.start, now)} – ${dayName(span.last, now)}`
}

/** "4 days", "3 weeks", "About 10 months": how long a multi-day event runs. */
export function formatDuration(days) {
  if (days <= 13) return `${days} days`
  if (days <= 60) return `${Math.round(days / 7)} weeks`
  return `About ${Math.round(days / 30)} months`
}

/**
 * The date line on a tile. Always shows the end when there is one:
 *   "Thu Oct 15 · 9–10:30 AM"     timed (clock times as compactTimeRange writes them)
 *   "Thu Oct 15 · All day"        one whole day
 *   "Tue Oct 13 – Fri Oct 16"     several days
 *   "Ongoing · until Sun Mar 21"  several days, already started
 * The year is added to a date that is not in `now`'s year.
 */
export function formatWhen(event, now = new Date()) {
  const span = eventSpan(event)
  // A series whose listed session is over: its next date is somewhere before `until`.
  if (span.series && span.end <= now) return `More dates until ${dayName(span.until, now)}`
  if (span.multiDay) {
    if (span.start < now) return `Ongoing · until ${dayName(span.last, now)}`
    return `${dayName(span.start, now)} – ${dayName(span.last, now)}`
  }
  if (span.allDay) return `${dayName(span.start, now)} · All day`
  return `${dayName(span.start, now)} · ${compactTimeRange(span.start, span.end)}`
}

/** The panel's date block: { main, sub }. The year is in `main` when it is not this one. */
export function formatWhenLong(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.multiDay) {
    const withYear = span.start.getFullYear() !== span.last.getFullYear() || span.start.getFullYear() !== now.getFullYear()
    const hours = span.allDay ? 'all day' : `starts ${clockTime(span.start)}, ends ${clockTime(span.end)}`
    return {
      main: `${longDate(span.start, withYear)} – ${longDate(span.last, withYear)}`,
      sub: `${formatDuration(span.days)} · ${hours}`,
    }
  }
  const main = longDate(span.start, span.start.getFullYear() !== now.getFullYear())
  if (span.allDay) return { main, sub: 'All day' }
  const hours = compactTimeRange(span.start, span.end)
  if (span.series && span.end <= now) {
    return { main: `More dates until ${longDate(span.until, span.until.getFullYear() !== now.getFullYear())}`, sub: `${hours} · the first was ${dayName(span.start, now)}` }
  }
  return { main, sub: span.series ? `${hours} · more dates until ${dayName(span.until, now)}` : hours }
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
      // "Tuesday, April 27, 2027": a day in another year says which.
      const date = longDate(day, day.getFullYear() !== today.getFullYear())
      let title = date
      let subtitle = null
      if (key === 'now') [title, subtitle] = ['Happening now', 'Started earlier, still running']
      else if (offset === 0) [title, subtitle] = ['Today', date]
      else if (offset === 1) [title, subtitle] = ['Tomorrow', date]
      return { key, day: key === 'now' ? today : day, title, subtitle, events: [...list].sort(byStart) }
    })
}

/** "11 AM–3 PM", or just the start when there is no end: compactTimeRange, the one style
 *  every page writes times in. Kept for the code that calls it by this name. */
export function formatTimeRange(startIso, endIso) {
  return compactTimeRange(startIso, endIso)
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

/** "Wed Oct 14 · 11 AM", in the viewer's time zone. The admin tables use it. */
export function formatDateLine(iso, now = new Date()) {
  const d = new Date(iso)
  return `${dayName(d, now)} · ${clockTime(d)}`
}

/**
 * The day as event apps say it: "Today", "Tomorrow", the bare weekday within the
 * next six days ("Friday"), then "Fri Nov 13" (with the year only when it is not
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
  return dayName(d, now)
}

// --- Clock times: one style on every page ---------------------------------------------
// "7 PM", "7:30 PM", "7:30–9 PM", "9 AM–2 PM" where the viewer's locale uses AM/PM, and
// "19:00", "19:30–21:00" where it uses a 24-hour clock. Minutes only when they are not
// :00, the meridiem once when both ends share it, an unspaced en dash, and a no-break
// space before AM/PM so a narrow line never leaves "PM" alone on the next one.

let twelveHours = null
/** Whether the viewer's locale tells time with AM/PM (true) or on a 24-hour clock. */
export const usesTwelveHours = () =>
  (twelveHours ??= new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions().hour12 !== false)

const pad2 = (n) => String(n).padStart(2, '0')
const NBSP = ' '

function clockParts(d) {
  const h = d.getHours()
  const m = d.getMinutes()
  const hour = h % 12 || 12
  return { text: m ? `${hour}:${pad2(m)}` : `${hour}`, half: h >= 12 ? 'PM' : 'AM' }
}

/** "7 PM", "7:30 AM", or "19:00" on a 24-hour clock: one time, written the way the ends
 *  of compactTimeRange are. Takes an ISO string or a Date. */
export function clockTime(value, { hour12 = usesTwelveHours() } = {}) {
  const d = new Date(value)
  if (!hour12) return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`
  const p = clockParts(d)
  return `${p.text}${NBSP}${p.half}`
}

/**
 * "12–1 PM", "7:30–9 PM", "9 AM–2 PM", or "7 PM" with no end; "14:00–16:00" on a
 * 24-hour locale. An end at or before the start says nothing, so only the start shows
 * (some listings repeat the start as the end). Takes ISO strings or Dates.
 */
export function compactTimeRange(startIso, endIso, { hour12 = usesTwelveHours() } = {}) {
  const start = new Date(startIso)
  const end = endIso ? new Date(endIso) : null
  if (!end || !(end > start)) return clockTime(start, { hour12 })
  if (!hour12) return `${clockTime(start, { hour12 })}–${clockTime(end, { hour12 })}`
  const s = clockParts(start)
  const e = clockParts(end)
  return s.half === e.half ? `${s.text}–${e.text}${NBSP}${s.half}` : `${s.text}${NBSP}${s.half}–${e.text}${NBSP}${e.half}`
}

/** The deck's date block: a calendar tile plus "Friday · 12–1 PM" (or "· All day"). */
export function deckWhen(event, now = new Date(), opts = {}) {
  const span = eventSpan(event)
  const tile = monthDay(event.start_time)
  if (span.multiDay || (span.series && span.end <= now)) return { tile, line: formatWhen(event, now) }
  if (span.allDay) return { tile, line: `${relativeDay(event.start_time, now)} · All day` }
  return { tile, line: `${relativeDay(event.start_time, now)} · ${compactTimeRange(span.start, span.end, opts)}` }
}

// Calendar days from `now`'s day to `d`'s, in the viewer's time zone (a day across a
// daylight saving change is 23 or 25 hours long, hence the rounding).
const daysFrom = (now, d) => Math.round((startOfDay(d) - startOfDay(now)) / DAY_MS)

// Made once each: a Catalog list formats a few hundred dates per render.
const DAY_NAME = {}
const dayFormat = (withYear) =>
  (DAY_NAME[withYear] ??= new Intl.DateTimeFormat(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    ...(withYear ? { year: 'numeric' } : {}),
  }))

/** "Sat Nov 21" (in the viewer's locale's order, without its commas), with the year
 *  when it is not `now`'s: the one short date every page writes. */
function dayName(d, now) {
  return dayFormat(d.getFullYear() !== now.getFullYear())
    .formatToParts(d)
    .filter((part) => part.type !== 'literal')
    .map((part) => part.value)
    .join(' ')
}

/** "Today", "Tomorrow", or "Sat Nov 21". */
function shortDay(d, now) {
  const offset = daysFrom(now, d)
  if (offset === 0) return 'Today'
  if (offset === 1) return 'Tomorrow'
  return dayName(d, now)
}

/**
 * When an event starts, in a few words, for cards and the daily picks:
 *   "Today · 6 PM", "Tomorrow · 9:30 AM", "Sat Nov 21 · 2 PM"   timed (clockTime)
 *   "Sat Nov 21 · All day"                                    one whole day
 *   "Sat Nov 21 – Mon Nov 23", "Until Sun Nov 22"              several days
 * In the viewer's time zone and clock (12 or 24 hours, as their locale has it).
 */
export function whenShort(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.series && span.end <= now) return `Until ${dayName(span.until, now)}`
  if (span.multiDay) {
    if (span.start <= now) return `Until ${dayName(span.last, now)}`
    return `${shortDay(span.start, now)} – ${dayName(span.last, now)}`
  }
  const day = shortDay(span.start, now)
  return span.allDay ? `${day} · All day` : `${day} · ${clockTime(span.start)}`
}

/**
 * How soon, as a nudge beside the date: "Starts in 25 min", "Starts in 2 hours" (later
 * today), "Tomorrow", "In 3 days", "In 2 weeks"; "Happening now" once it has begun and
 * until it ends (a timed event with no end counts as an hour long), "Ended" after.
 */
export function timeUntil(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.start <= now) {
    const end = span.end ?? (span.allDay ? new Date(startOfDay(span.start).getTime() + DAY_MS) : new Date(span.start.getTime() + HOUR_MS))
    if (end > now) return 'Happening now'
    return span.series ? 'More dates to come' : 'Ended'
  }
  const days = daysFrom(now, span.start)
  if (days === 0) {
    const minutes = Math.round((span.start - now) / 60_000)
    if (minutes < 1) return 'Starting now'
    if (minutes < 60) return `Starts in ${minutes} min`
    const hours = Math.round(minutes / 60)
    return `Starts in ${hours} ${hours === 1 ? 'hour' : 'hours'}`
  }
  if (days === 1) return 'Tomorrow'
  if (days < 14) return `In ${days} days`
  return `In ${Math.round(days / 7)} weeks`
}

/**
 * An event already under way, in a few words, for cards and the panel; null before it
 * starts. A timed event: "Just started" (under 10 minutes), "Started 25 min ago",
 * "Started 2h ago", with " · until 8:30 PM" when its end is known; an all-day or
 * multi-day event that is on: "Happening now"; "Ended" once its end has passed (a timed
 * event with no end is taken to run on). A series between sessions is null: its next
 * date is not known yet. In the viewer's time zone and clock (clockTime).
 */
export function underWay(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.start > now) return null
  if (span.allDay || span.multiDay) {
    const end = span.multiDay ? span.end : new Date(startOfDay(span.last).getTime() + DAY_MS)
    return end > now ? 'Happening now' : 'Ended'
  }
  if (span.end && span.end <= now) return span.series ? null : 'Ended'
  const minutes = Math.floor((now - span.start) / 60_000)
  const ago = minutes < 10 ? 'Just started' : minutes < 60 ? `Started ${minutes} min ago` : `Started ${Math.floor(minutes / 60)}h ago`
  return span.end ? `${ago} · until ${clockTime(span.end)}` : ago
}

/** True while the event is on (underWay says something other than "Ended"). */
export function isUnderWay(event, now = new Date()) {
  const text = underWay(event, now)
  return text !== null && text !== 'Ended'
}
