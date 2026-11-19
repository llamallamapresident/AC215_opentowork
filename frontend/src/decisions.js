// The three answers a user can give an event (DESIGN.md section 2), plus the heart
// ("Interested"), as plain functions that call the API and return the event as it should
// now look (or null when it should disappear). Every surface that decides (the deck,
// tiles, the detail panel, chat cards, the daily picks) uses these, so the rules live
// in one place.
//
// Each one also publishes the new state on the event bus (eventBus.js) once its calls
// succeed, so every other list showing the event (the deck under the picks, Catalog's
// remembered list, Social's plans) updates at once. A failed call publishes nothing:
// the caller puts back what it showed, and nothing else ever saw it.
import api from './api.js'
import { publishEventChange } from './eventBus.js'

/** Tell every list, then hand the event back to the caller. */
function decided(event) {
  publishEventChange(event)
  return event
}

/** I'll go: open the sign-up page, mark going, save it to the user's plans, tell the recommender. */
export async function mustGo(event) {
  // Open the sign-up page before any await: browsers only allow window.open while
  // still inside the click, and an await ends that window.
  if (event.rsvp_url) window.open(event.rsvp_url, '_blank', 'noopener')
  await Promise.all([api.setRsvp(event.id, 'going'), api.recordInteraction(event.id, 'like')])
  return decided({ ...event, rsvp_status: 'going', liked: true })
}

/**
 * Undo I'll go: take it off the user's plans. The heart (the recommender's like) stays
 * as it is; the user only changed their plans.
 */
export async function undoMustGo(event) {
  await api.deleteRsvp(event.id)
  return decided({ ...event, rsvp_status: 'none' })
}

/** Maybe: save it to the user's plans, tell the recommender. */
export async function mightGo(event) {
  await Promise.all([api.setRsvp(event.id, 'interested'), api.recordInteraction(event.id, 'like')])
  return decided({ ...event, rsvp_status: 'interested', liked: true })
}

/** Undo Maybe: take it off the user's plans. The heart stays, as with undoing I'll go. */
export async function undoMightGo(event) {
  await api.deleteRsvp(event.id)
  return decided({ ...event, rsvp_status: 'none' })
}

/**
 * Not for me: tell the recommender and drop it from the user's plans if it was there.
 * The card stays where it is, marked `dismissed` (what it was before, for Undo), until
 * the user leaves the page (useEventList.js); the backend hides it from then on.
 */
export async function notForMe(event) {
  const calls = [api.recordInteraction(event.id, 'dislike')]
  if (event.rsvp_status !== 'none') calls.push(api.deleteRsvp(event.id))
  await Promise.all(calls)
  return decided({
    ...event,
    rsvp_status: 'none',
    liked: false,
    dismissed: { rsvp_status: event.rsvp_status, liked: Boolean(event.liked) },
  })
}

/**
 * Undo Not for me: a later signal replaces the dislike (the feed hides an event only
 * while its latest signal is a dislike): a like if it was hearted before, else a skip.
 * An I'll go or Maybe it had is restored.
 */
export async function undoNotForMe(event) {
  const before = event.dismissed
  const calls = [api.recordInteraction(event.id, before.liked ? 'like' : 'skip')]
  if (before.rsvp_status !== 'none') calls.push(api.setRsvp(event.id, before.rsvp_status))
  await Promise.all(calls)
  return decided({ ...event, rsvp_status: before.rsvp_status, liked: before.liked, dismissed: null })
}

/**
 * Remove from the user's plans without telling the recommender anything. Null tells the
 * caller (a list of plans) to drop the event; every other list just sees the RSVP gone.
 */
export async function removeFromList(event) {
  await api.deleteRsvp(event.id)
  publishEventChange({ ...event, rsvp_status: 'none' })
  return null
}

/**
 * The heart, or taking it back: a signal for the recommender ("more like this") that
 * saves nothing to the user's plans. A like marks it; a skip withdraws it without hiding
 * the event the way Not for me does.
 */
export async function toggleInterest(event) {
  const liked = !event.liked
  await api.recordInteraction(event.id, liked ? 'like' : 'skip')
  return decided({ ...event, liked })
}
