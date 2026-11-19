// Social's logic (pages/Social.jsx), kept out of React so it can be tested: the friends'
// plans (and one friend's), the row's short line, the invite, and friendly words for what
// the friends API can answer. The user's own plans have a page of their own, Saved
// (pages/Saved.jsx, saved.js), which shares the row's day groups and line from here.
//
// Friends' plans are the events GET /friends/plans lists, soonest first: upcoming events
// a friend is going to, each card with the user's own state too. A row the user marks Not
// for me stays (with its pill and Undo) instead of jumping out from under the finger, and
// settles when the page is next shown (settlePlans), as a reload would.
import { compactTimeRange, decisionState, eventPlace, eventSpan, formatRange, groupByDay, startOfDay } from './format.js'

// --- Friends' plans ----------------------------------------------------------------

/** ?friend= as a username (what a search box would send), or null when absent or not one. */
export function planFriend(value) {
  const name = searchQuery(value)
  return name.length >= 3 ? name : null
}

/** True when `username` is among the friends the card says are going. */
export const isFriendGoing = (event, username) => (event.friends_going ?? []).some((f) => f?.username === username)

/** The rows on screen: every friend's plan, or with `friend`, the ones that friend is
 *  going to (the "4 plans" on a friend's row). */
export function filterPlans(plans, friend = null) {
  return friend ? plans.filter((e) => isFriendGoing(e, friend)) : plans
}

/**
 * The plans as they should look when the page is shown again: a friend's plan the user
 * said Not for me to is gone, as a reload would have it (GET /friends/plans leaves out
 * what the caller turned down, until an Undo).
 */
export function settlePlans(plans) {
  const kept = plans.filter((e) => !e.dismissed)
  return kept.length === plans.length ? plans : kept
}

/**
 * A fresh response over what the page showed. The endpoint leaves out what the user
 * marked Not for me, so a row marked that way on this page is gone from it; one answered
 * before the dislike landed keeps its mark while the fresh card agrees (nothing saved
 * since), rather than coming back as if untouched.
 */
export function refreshPlans(previous, fresh = []) {
  const before = new Map((previous ?? []).map((e) => [e.id, e]))
  return fresh.map((event) => {
    const old = before.get(event.id)
    return old?.dismissed && decisionState(event) === null ? { ...event, dismissed: old.dismissed } : event
  })
}

/** Day groups for the list: "Happening now", "Today", "Tomorrow", then dates (format.js). */
export function planDays(events, now = new Date()) {
  return groupByDay(events, now)
}

const capitalize = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text)

/** The time part of a row: "6–8 PM", "All day", "Until Sun, Nov 22". The day is the group's. */
export function planWhen(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.multiDay) return capitalize(formatRange(event, now))
  if (span.allDay) return 'All day'
  return compactTimeRange(event.start_time, event.end_time)
}

/** "6–8 PM · Science Center Hall C", or the time alone when the place is unknown. */
export function planLine(event, now = new Date()) {
  return [planWhen(event, now), eventPlace(event)?.name].filter(Boolean).join(' · ')
}

/** The day the row's date block shows: its start, or today for one that began earlier
 *  and is still on (it sits under "Happening now"). */
export function planDay(event, now = new Date()) {
  const start = new Date(event.start_time)
  return start < startOfDay(now) ? startOfDay(now) : start
}

// --- Friends -----------------------------------------------------------------------

/** username -> how many of the friends' plans they are going to. */
export function plansByFriend(friendsPlans = []) {
  const counts = new Map()
  for (const event of friendsPlans) {
    for (const friend of event.friends_going ?? []) {
      if (friend?.username) counts.set(friend.username, (counts.get(friend.username) ?? 0) + 1)
    }
  }
  return counts
}

/** "@maya wants to be friends.", "@maya and 2 others want to be friends." */
export function requestsLine(incoming = []) {
  if (incoming.length === 0) return null
  const first = `@${incoming[0].username}`
  if (incoming.length === 1) return `${first} wants to be friends.`
  const others = incoming.length - 1
  return `${first} and ${others === 1 ? '1 other' : `${others} others`} want to be friends.`
}

/** "No plans yet", "1 plan", "3 plans". */
export function plansLabel(count) {
  if (!count) return 'No plans yet'
  return count === 1 ? '1 plan' : `${count} plans`
}

/** What a search box holds, as GET /users/search wants it: no leading @, lowercase, only
 *  the characters a username can have, at most 20. */
export function searchQuery(text) {
  return String(text ?? '')
    .trim()
    .replace(/^@+/, '')
    .toLowerCase()
    .replace(/[^a-z0-9_]/g, '')
    .slice(0, 20)
}

/** Where the user stands with a search result: 'friends', 'sent' (they asked), 'incoming'
 *  (asked by them: Accept), or 'add'. */
export function personState(person) {
  if (person?.friendship === 'accepted') return 'friends'
  if (person?.friendship === 'pending') return person.direction === 'outgoing' ? 'sent' : 'incoming'
  return 'add'
}

/** The text the invite button shares or copies. */
export function inviteText(username, origin = window.location.origin) {
  return `Add me on Yardbird: @${username}, ${origin}/register`
}

/**
 * Friendly words for a failed friends call, never the backend's raw text. `username` is
 * who the user was acting on. The two 409s are worded by the backend for people already
 * ("You already asked them", "You're already friends").
 */
export function friendError(err, username) {
  const status = err?.status
  const detail = typeof err?.detail === 'string' ? err.detail.toLowerCase() : ''
  if (status === 404) return username ? `There's no one called @${username} anymore.` : 'That account no longer exists.'
  if (status === 409) return detail.includes('asked') ? 'You already asked them.' : "You're already friends."
  if (status === 422) return "That's you! Share your invite instead."
  if (status === undefined || status === 0) return "Couldn't reach Yardbird. Check your connection and try again."
  return 'Something went wrong. Try again in a moment.'
}
