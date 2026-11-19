// Saved's logic (pages/Saved.jsx), kept out of React so it can be tested: the user's own
// plans (GET /me/plans: what they said I'll go, Maybe or ♥ Interested to), the All ·
// Going · Maybe · Interested filter, the "Next up" pick, and the changes a row can make,
// built from decisions.js so the rules (and the event bus) stay in one place. The day
// groups and each row's time and place line are Social's (social.js planDays, planLine).
//
// Saved is { events, base }: the events soonest first, and `base`, each event's decision
// ({ rsvp_status, liked }) when the list last settled. A row stays where it is while the
// user is on the page, whatever they change: in Going after a switch to Maybe, faded with
// Undo after Remove. Rows settle (settleSaved) when the filter changes and when the page
// is next shown, as a reload would have them.
import { mightGo, mustGo, toggleInterest, undoMightGo, undoMustGo, undoNotForMe } from './decisions.js'
import { applyEventChange } from './eventBus.js'
import { decisionState, eventSpan, isUnderWay, underWay } from './format.js'

/** The filter over the list, in order: `value` is ?show= (absent means all), `state` the
 *  decisionState it keeps (format.js DECISION_LABELS: interested is Maybe, liked the ♥). */
export const SAVED_FILTERS = Object.freeze([
  Object.freeze({ value: 'all', label: 'All', state: null }),
  Object.freeze({ value: 'going', label: 'Going', state: 'going' }),
  Object.freeze({ value: 'maybe', label: 'Maybe', state: 'interested' }),
  Object.freeze({ value: 'interested', label: 'Interested', state: 'liked' }),
])

const KIND_BY_STATE = { going: 'going', interested: 'maybe', liked: 'interested' }

/** ?show= as one of SAVED_FILTERS' values; anything else is 'all'. */
export function savedFilter(value) {
  return SAVED_FILTERS.some((f) => f.value === value) ? value : 'all'
}

/** Which kind of saved an event (or a `base` entry) is: 'going', 'maybe' or 'interested'
 *  (a SAVED_FILTERS value), or null when it is not saved (or was turned down). */
export function savedKind(event) {
  return KIND_BY_STATE[decisionState(event)] ?? null
}

/** True while the user has the event saved: Going, Maybe, or the heart. */
export const isSaved = (event) => savedKind(event) !== null

/** The decision fields a row can be put back to. */
const decisionOf = (event) => ({ rsvp_status: event.rsvp_status ?? 'none', liked: Boolean(event.liked) })

const byStart = (a, b) => new Date(a.start_time) - new Date(b.start_time) || a.id - b.id

/** Saved from GET /me/plans' events, settled. */
export function makeSaved(events = []) {
  const list = events.filter(Boolean).sort(byStart)
  return { events: list, base: new Map(list.map((e) => [e.id, decisionOf(e)])) }
}

/**
 * Saved as it should look when shown again, or after the filter changes: rows the user
 * took out (Remove, or Not for me in the panel) are gone, and every row's base is what
 * it is now. The same object when nothing would change.
 */
export function settleSaved(saved) {
  const events = saved.events.filter(isSaved)
  const unchanged = events.length === saved.events.length && events.every((e) => {
    const base = saved.base.get(e.id)
    return base && base.rsvp_status === (e.rsvp_status ?? 'none') && base.liked === Boolean(e.liked)
  })
  return unchanged ? saved : makeSaved(events)
}

/**
 * A fresh GET /me/plans over what the page shows. A row the user took out while the call
 * was in flight is not in the answer: it keeps its place (with Undo) until the page
 * settles. One that answered before a Not for me landed keeps the mark while the fresh
 * card agrees. A row keeps its base; a new one starts from what it is.
 */
export function refreshSaved(previous, fresh = []) {
  if (!previous) return makeSaved(fresh)
  const before = new Map(previous.events.map((e) => [e.id, e]))
  const freshIds = new Set(fresh.map((e) => e.id))
  const events = fresh.map((event) => {
    const old = before.get(event.id)
    return old?.dismissed && decisionState(event) === null ? { ...event, dismissed: old.dismissed } : event
  })
  for (const old of previous.events) if (!freshIds.has(old.id) && !isSaved(old)) events.push(old)
  events.sort(byStart)
  const base = new Map(events.map((e) => [e.id, previous.base.get(e.id) ?? decisionOf(e)]))
  return { events, base }
}

/**
 * Saved with a published decision applied (eventBus.applyEventChange's result for the
 * events), plus `added`: an event saved somewhere else on this screen (the daily picks
 * over the page) that the list does not hold yet. Same object when nothing changed.
 */
export function withSavedEvents(saved, events, added = null) {
  let next = events
  if (added && isSaved(added) && added.start_time && !events.some((e) => e.id === added.id)) {
    next = [...events, added].sort(byStart)
  }
  if (next === saved.events) return saved
  const base = new Map(saved.base)
  for (const event of next) if (!base.has(event.id)) base.set(event.id, decisionOf(event))
  return { events: next, base }
}

/** Saved with one change from the event bus: merged into its row, the row dropped for
 *  { removed }, or the event added when it was saved somewhere the list did not show. */
export function applySavedChange(saved, change) {
  return withSavedEvents(saved, applyEventChange(saved.events, change), change?.removed ? null : change)
}

/** The rows under a filter. A row keeps its place under the filter it was in when the
 *  list last settled, whatever it is now; All keeps every row until then. */
export function filterSaved(saved, show) {
  const filter = savedFilter(show)
  if (filter === 'all') return saved.events
  return saved.events.filter((e) => savedKind(e) === filter || savedKind(saved.base.get(e.id)) === filter)
}

/** { all, going, maybe, interested }: the count on each segment, by what is saved now. */
export function countSaved(saved) {
  const counts = { all: 0, going: 0, maybe: 0, interested: 0 }
  for (const event of saved.events) {
    const kind = savedKind(event)
    if (!kind) continue
    counts.all += 1
    counts[kind] += 1
  }
  return counts
}

/**
 * "Next up": the soonest event the user is going to that has not passed. One under way
 * counts (it is where they should be); a multi-day event already running does not (it
 * is the backdrop of the week, not the next thing to go to), and neither does one that
 * has ended or a series between its dates. Null when nothing qualifies.
 */
export function nextUp(events, now = new Date()) {
  let best = null
  for (const event of events) {
    if (decisionState(event) !== 'going') continue
    const span = eventSpan(event)
    if (span.start <= now && (span.multiDay || !isUnderWay(event, now))) continue
    if (!best || byStart(event, best) < 0) best = event
  }
  return best
}

/** The under-way cue for a row ("Started 25 min ago · until 8 PM", "Happening now"), or
 *  null before it starts, after it ends, and for a multi-day event (its day group,
 *  "Happening now", says it already). */
export function liveCue(event, now = new Date()) {
  if (eventSpan(event).multiDay || !isUnderWay(event, now)) return null
  return underWay(event, now)
}

/** Drop the RSVP, keeping the heart that came with it. */
async function dropRsvp(event) {
  if (event.rsvp_status === 'going') return undoMustGo(event)
  if (event.rsvp_status === 'interested') return undoMightGo(event)
  return event
}

/**
 * Move a saved event to another kind: 'going' (I'll go, which opens its sign-up page as
 * it does everywhere), 'maybe', or 'interested' (the heart alone: the RSVP goes, the
 * heart stays or is added). One call after another, each on the last one's result, so
 * every list hears the final state last. Returns the event as it now is.
 */
export async function changeSaved(event, kind) {
  if (kind === 'going') return mustGo(event)
  if (kind === 'maybe') return mightGo(event)
  const next = await dropRsvp(event)
  return next.liked ? next : toggleInterest(next)
}

/** Remove from Saved: the RSVP goes, then the heart, telling the recommender nothing
 *  against the event (a skip, not Not for me). Returns the event as it now is. */
export async function removeSaved(event) {
  const next = await dropRsvp(event)
  return next.liked ? toggleInterest(next) : next
}

/**
 * Undo: put a row back to `before` (its base). Not for me (from the panel) is undone the
 * way it is everywhere; I'll go again does not reopen the sign-up page the user already
 * saw. Returns the event as it now is.
 */
export async function restoreSaved(event, before) {
  if (event.dismissed) return undoNotForMe(event)
  if (!before) return event
  if (before.rsvp_status === 'going') return { ...(await mustGo({ ...event, rsvp_url: null })), rsvp_url: event.rsvp_url }
  if (before.rsvp_status === 'interested') return mightGo(event)
  return before.liked && !event.liked ? toggleInterest(event) : event
}

/** Plain words for a failed load. api.js words a lost connection and a server fault. */
export function savedError(err) {
  const status = err?.status
  if (status === 0 || status >= 500) return err.message
  return 'Something went wrong. Try again in a moment.'
}
