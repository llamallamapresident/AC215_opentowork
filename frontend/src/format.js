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

/** "Wed, Oct 14 · 11:00 AM", in the viewer's time zone. */
export function formatDateLine(iso) {
  const d = new Date(iso)
  const date = d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
  const time = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  return `${date} · ${time}`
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

/** "Wednesday, October 14". */
export function formatLongDate(iso) {
  return new Date(iso).toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })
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
