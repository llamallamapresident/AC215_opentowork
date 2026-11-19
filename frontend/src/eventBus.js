// One truth about the user's decisions across every list of events (spec D13). A heart,
// an RSVP, Not for me or an undo can happen on any surface (the deck, a Catalog tile,
// the event panel, a chat card, the daily picks), and the same event is often shown on
// several at once: the picks pop up over the deck and share its top cards. Without this,
// the deck behind would still offer an event the user just said they are going to, and
// its next swipe would send a dislike against a fresh RSVP.
//
// decisions.js publishes the event each decision returns, once its API calls succeed.
// useEventList.js applies it to every list it remembers and to the list on screen. A
// page that keeps events in its own state (a chat transcript, the day's picks) can
// subscribe too and use applyEventChange, which keeps the same rules.
//
// A change is the event as it should now look, or { id, removed: true } for an event
// that should leave every list. Only the decision fields travel (DECISION_FIELDS): each
// list keeps its own copy of the rest, so a plan published from Social never wipes a
// feed card's score, match or reasons.

/** What a decision changes on an EventCard: the RSVP, the heart, and Not for me (with
 *  what it was before, for its Undo). */
export const DECISION_FIELDS = ['rsvp_status', 'liked', 'dismissed']

const listeners = new Set()

/** Tell every subscriber that an event changed. A listener that throws is logged and
 *  skipped: one broken list never keeps the news from the others. */
export function publishEventChange(change) {
  if (!change || change.id == null) return
  for (const listener of [...listeners]) {
    try {
      listener(change)
    } catch (err) {
      console.error('An event list failed to apply a change', err)
    }
  }
}

/** Call `listener(change)` on every published change; returns the unsubscribe function. */
export function subscribeEventChanges(listener) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

// `dismissed` is a small object ({rsvp_status, liked}), a fresh one per decision, so
// "the same" means the same fields, not the same object.
function same(a, b) {
  if (Object.is(a, b)) return true
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false
  const keys = Object.keys(a)
  return keys.length === Object.keys(b).length && keys.every((key) => Object.is(a[key], b[key]))
}

/** `event` with the decision fields `change` carries, or `event` itself when they
 *  already match. A field the change does not carry is left as it is. */
export function mergeEventChange(event, change) {
  let next = event
  for (const field of DECISION_FIELDS) {
    if (!Object.prototype.hasOwnProperty.call(change, field) || same(event[field], change[field])) continue
    if (next === event) next = { ...event }
    next[field] = change[field]
  }
  return next
}

/**
 * `events` with `change` applied: the event with its id merged (mergeEventChange), or
 * dropped for { id, removed: true }. The same array when nothing changed (no matching
 * id, or the values were already there), so a list that does not hold the event is not
 * re-rendered. Anything but an array (null while a list loads) is returned as is.
 */
export function applyEventChange(events, change) {
  if (!Array.isArray(events) || !change || change.id == null) return events
  if (!events.some((e) => e?.id === change.id)) return events
  if (change.removed) return events.filter((e) => e?.id !== change.id)
  let changed = false
  const next = events.map((e) => {
    if (e?.id !== change.id) return e
    const merged = mergeEventChange(e, change)
    if (merged !== e) changed = true
    return merged
  })
  return changed ? next : events
}

/**
 * `load()` (a promise of an event list) with every change published while it was in
 * flight applied to what it resolves to. A response the server wrote before a decision
 * would otherwise undo it on screen: the feed requested as Discover opens, answered just
 * after the user said "I'll go" in the picks over it.
 */
export async function loadWithChanges(load) {
  const missed = []
  const stop = subscribeEventChanges((change) => missed.push(change))
  try {
    const list = await load()
    return missed.reduce(applyEventChange, list)
  } finally {
    stop()
  }
}
