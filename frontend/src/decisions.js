// The three answers a user can give an event (DESIGN.md section 2), plus "I'm
// interested", as plain functions that call the API and return the event as it should now
// look (or null when it should disappear). The tile's shortcuts and the detail panel both
// use these, so the rules live in one place.
import api from './api.js'

/** Must go: open the sign-up page, mark going, save to My list, tell the recommender. */
export async function mustGo(event) {
  // Open the sign-up page before any await: browsers only allow window.open while
  // still inside the click, and an await ends that window.
  if (event.rsvp_url) window.open(event.rsvp_url, '_blank', 'noopener')
  await Promise.all([api.setRsvp(event.id, 'going'), api.recordInteraction(event.id, 'like')])
  return { ...event, rsvp_status: 'going', liked: true }
}

/**
 * Undo Must go: take it off My list. The heart (the recommender's like) stays as it is;
 * the user only changed their plans.
 */
export async function undoMustGo(event) {
  await api.deleteRsvp(event.id)
  return { ...event, rsvp_status: 'none' }
}

/** Might go: save to My list, tell the recommender. */
export async function mightGo(event) {
  await Promise.all([api.setRsvp(event.id, 'interested'), api.recordInteraction(event.id, 'like')])
  return { ...event, rsvp_status: 'interested', liked: true }
}

/** Not for me: tell the recommender, drop it from My list if it was there, hide it. */
export async function notForMe(event) {
  const calls = [api.recordInteraction(event.id, 'dislike')]
  if (event.rsvp_status !== 'none') calls.push(api.deleteRsvp(event.id))
  await Promise.all(calls)
  return null
}

/** Remove from My list without telling the recommender anything. */
export async function removeFromList(event) {
  await api.deleteRsvp(event.id)
  return null
}

/**
 * I'm interested, or taking it back: a signal for the recommender ("more like this")
 * that saves nothing to My list. A like marks it; a skip withdraws it without hiding the
 * event the way Not for me does.
 */
export async function toggleInterest(event) {
  const liked = !event.liked
  await api.recordInteraction(event.id, liked ? 'like' : 'skip')
  return { ...event, liked }
}
