// The twelve fields an admin may edit on an event (db.OVERRIDABLE_FIELDS in the
// backend, and exactly the fields of a ManualEvent), how each travels between the
// API's JSON and an <input>, and the diff that turns a filled-in form into the
// override set PUT /admin/events/{id}/overrides expects. No React, so the rules are
// testable on their own (eventFields.test.js).

export const CATEGORIES = ['career', 'social', 'academic', 'other']

// `kind` picks the input and the conversions below. Order is the order on screen.
export const FIELDS = [
  { name: 'title', label: 'Title', kind: 'text', required: true },
  { name: 'category', label: 'Category', kind: 'category' },
  { name: 'start_time', label: 'Starts', kind: 'datetime', required: true },
  { name: 'end_time', label: 'Ends', kind: 'datetime' },
  { name: 'location_name', label: 'Place', kind: 'text' },
  { name: 'location_address', label: 'Address', kind: 'text' },
  { name: 'location_lat', label: 'Latitude', kind: 'number', min: -90, max: 90 },
  { name: 'location_lng', label: 'Longitude', kind: 'number', min: -180, max: 180 },
  { name: 'image_url', label: 'Image URL', kind: 'url' },
  { name: 'rsvp_url', label: 'RSVP URL', kind: 'url' },
  { name: 'source_url', label: 'Event page URL', kind: 'url', required: true },
  { name: 'description', label: 'Description', kind: 'textarea' },
]

const pad = (n) => String(n).padStart(2, '0')

/** ISO 8601 -> the value an <input type="datetime-local"> shows, in the viewer's zone. */
export function toLocalInput(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
  // Seconds only when there are some. The input hides them by default, and a scraped
  // 11:00:30 shown as 11:00 would read back 30 seconds early and count as an edit.
  return d.getSeconds() ? `${value}:${pad(d.getSeconds())}` : value
}

/** API value -> what the input holds. null becomes an empty string. */
export function toInput(field, value) {
  if (value === null || value === undefined) return ''
  if (field.kind === 'datetime') return toLocalInput(value)
  return String(value)
}

/** What the input holds -> the API value. Empty means null; a local time becomes an
 *  ISO 8601 instant (UTC), which the backend stores and shows back in any zone. */
export function fromInput(field, text) {
  const trimmed = (text ?? '').trim()
  if (trimmed === '') return null
  if (field.kind === 'datetime') {
    const d = new Date(trimmed) // no offset in the text, so it is read as local time
    return Number.isNaN(d.getTime()) ? trimmed : d.toISOString() // let the backend 422 nonsense
  }
  if (field.kind === 'number') return Number(trimmed)
  return trimmed
}

/** True when two API values differ. Times are compared as instants, so the same moment
 *  written with another offset is not a change; numbers as numbers. */
export function differs(field, a, b) {
  const aEmpty = a === null || a === undefined
  const bEmpty = b === null || b === undefined
  if (aEmpty || bEmpty) return aEmpty !== bEmpty
  if (field.kind === 'datetime') return new Date(a).getTime() !== new Date(b).getTime()
  if (field.kind === 'number') return Number(a) !== Number(b)
  return a !== b
}

/** An empty form: every field as an empty string. */
export function emptyForm() {
  return Object.fromEntries(FIELDS.map((f) => [f.name, '']))
}

/** The form for an AdminEvent: its effective values, as the inputs hold them. */
export function formFromEvent(event) {
  return Object.fromEntries(FIELDS.map((f) => [f.name, toInput(f, event[f.name])]))
}

/** What the extractor stored for a field, behind any override. AdminEvent.scraped only
 *  holds the overridden fields; for the rest the effective value is the scraped one. */
export function scrapedValue(event, name) {
  if (Object.hasOwn(event.overrides ?? {}, name)) return event.scraped?.[name] ?? null
  return event[name]
}

/**
 * The override set to PUT: every field whose form value differs from the scraped
 * value, with its new value (null when the admin cleared it). A field typed back to
 * the scraped value is left out, and since PUT replaces the whole set, its old
 * override goes away with it. A cleared field whose scraped value is already null is
 * not a change either.
 */
export function overridesFromForm(event, form) {
  const overrides = {}
  for (const field of FIELDS) {
    const desired = fromInput(field, form[field.name])
    if (differs(field, desired, scrapedValue(event, field.name))) overrides[field.name] = desired
  }
  return overrides
}

/** A ManualEvent body for POST /admin/events: the filled-in fields only. */
export function manualEventFromForm(form) {
  const body = {}
  for (const field of FIELDS) {
    const value = fromInput(field, form[field.name])
    if (value !== null) body[field.name] = value
  }
  return body
}
