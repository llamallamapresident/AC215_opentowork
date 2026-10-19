// The three answers a user can give an event (DESIGN.md section 2), plus "I'm
// interested", as plain functions that call the API and return the event as it should now
// look (or null when it should disappear). The tile's shortcuts and the detail panel both
// use these, so the rules live in one place.
import api from './api.js'

/** I'm Going: open the sign-up page, mark going, save to My list, tell the recommender. */
export async function mustGo(event) {
  // Open the sign-up page before any await: browsers only allow window.open while
  // still inside the click, and an await ends that window.
  if (event.rsvp_url) window.open(event.rsvp_url, '_blank', 'noopener')
  await Promise.all([api.setRsvp(event.id, 'going'), api.recordInteraction(event.id, 'like')])
  return { ...event, rsvp_status: 'going', liked: true }
}

/**
 * Undo I'm Going: take it off My list. The heart (the recommender's like) stays as it is;
 * the user only changed their plans.
 */
export async function undoMustGo(event) {
  await api.deleteRsvp(event.id)
  return { ...event, rsvp_status: 'none' }
}

/** Maybe I'll Go: save to My list, tell the recommender. */
export async function mightGo(event) {
  await Promise.all([api.setRsvp(event.id, 'interested'), api.recordInteraction(event.id, 'like')])
  return { ...event, rsvp_status: 'interested', liked: true }
}

/** Undo Maybe I'll Go: take it off My list. The heart stays, as with undoing I'm Going. */
export async function undoMightGo(event) {
  await api.deleteRsvp(event.id)
  return { ...event, rsvp_status: 'none' }
}

/**
 * Not for me: tell the recommender and drop it from My list if it was there. The card
 * stays where it is, marked `dismissed` (what it was before, for Undo), until the user
 * leaves the page (useEventList.js); the backend hides it from then on.
 */
export async function notForMe(event) {
  const calls = [api.recordInteraction(event.id, 'dislike')]
  if (event.rsvp_status !== 'none') calls.push(api.deleteRsvp(event.id))
  await Promise.all(calls)
  return {
    ...event,
    rsvp_status: 'none',
    liked: false,
    dismissed: { rsvp_status: event.rsvp_status, liked: Boolean(event.liked) },
  }
}

/**
 * Undo Not for me: a later signal replaces the dislike (the feed hides an event only
 * while its latest signal is a dislike): a like if it was hearted before, else a skip.
 * An I'm Going or Maybe I'll Go it had is restored.
 */
export async function undoNotForMe(event) {
  const before = event.dismissed
  const calls = [api.recordInteraction(event.id, before.liked ? 'like' : 'skip')]
  if (before.rsvp_status !== 'none') calls.push(api.setRsvp(event.id, before.rsvp_status))
  await Promise.all(calls)
  return { ...event, rsvp_status: before.rsvp_status, liked: before.liked, dismissed: null }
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
