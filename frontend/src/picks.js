// The daily picks' rules, as plain functions (components/DailyPicks.jsx and PromoCard.jsx
// draw them). No React, no API calls: when the pop-up may open by itself, what this
// browser remembers about today's pop-up, which picks are still open, and the words on
// the card.
//
// The pop-up (spec D8) offers up to three of the assistant's picks once a day. It must
// never get in the way: it opens by itself only at a calm moment of a calm page (a page
// view nobody has touched yet, nothing else open, no text being typed), and otherwise a
// small "Today's picks" pill offers it. ?picks=1 always opens it.
import { DECISION_LABELS, decisionState } from './format.js'

// --- When it may open --------------------------------------------------------------------

/** localStorage['yardbird.popup'] = 'off' turns the pop-up's own appearances off (no
 *  auto-open, no pill); ?picks=1 still opens it. Screenshot scripts set it. */
export const POPUP_KEY = 'yardbird.popup'
/** The pages it may open over by itself: where a user browses, not where they type or work. */
export const AUTO_OPEN_PATHS = ['/', '/catalog', '/social', '/saved']
/** The picks must be in hand this soon after the page view, or the moment has passed.
 *  The first page view of a day usually has to wait for the model (POST /me/picks: 1.5
 *  to 3 s live, longer now and then); at 1.5 s nearly every first visit missed it and got
 *  only the pill. Untouched is what keeps it calm: any tap, key, wheel or swipe in the
 *  meantime still means the pill instead. */
export const CALM_WINDOW_MS = 8000
/** It never opens sooner than this after the page view: the page shows first. */
export const SETTLE_MS = 600
/** Opening by itself waits at most this long for the first pick's photo, so the pop-up
 *  does not open on a bare band with the photo popping in a second later. */
export const ART_WAIT_MS = 1200
/** How long "Hidden · Undo" stays before the pop-up moves on. */
export const UNDO_MS = 5000
/** How much of an event's description Details shows. */
export const DETAILS_CHARS = 600
/** The interactions that mean the user is busy with the page. */
export const INTERACTIONS = ['pointerdown', 'keydown', 'wheel', 'touchmove']

/** True while the pop-up's own appearances are switched off. */
export function popupOff() {
  try {
    return localStorage.getItem(POPUP_KEY) === 'off'
  } catch {
    return false
  }
}

/** Pages it never shows on, not even from ?picks=1: the questionnaire and the admin area. */
export function gateBlocked(pathname) {
  return /^\/(welcome|manage)(\/|$)/.test(pathname ?? '')
}

/** A field the user types into: the pop-up never takes focus from it. */
export function isTextField(element) {
  if (!element || element === document.body) return false
  if (element.isContentEditable) return true
  const tag = element.tagName
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (tag !== 'INPUT') return false
  return !['button', 'checkbox', 'radio', 'range', 'submit', 'reset', 'image', 'color', 'file'].includes((element.type ?? '').toLowerCase())
}

/**
 * Whether the pop-up may open by itself now (spec 4.5): the picks arrived within
 * CALM_WINDOW_MS of the page view (`arrivedAfter`), nothing was touched since, no
 * other dialog is open, no event is open (?event=), focus is not in a text field, the
 * page is one it opens over, it has not been shown or waved away today, and this is not
 * the visit that finished the quiz (`firstVisit`).
 */
export function canAutoOpen({ pathname, search = '', arrivedAfter, interacted, dialogOpen, focusInField, seen, memory, off, firstVisit = false }) {
  if (off || seen || firstVisit || memory?.opened || memory?.dismissed) return false
  if (!AUTO_OPEN_PATHS.includes(pathname)) return false
  if (arrivedAfter > CALM_WINDOW_MS || interacted || dialogOpen || focusInField) return false
  return !new URLSearchParams(search).has('event')
}

/** Whether the "Today's picks" pill offers them: there are picks left and the pill was
 *  not waved away in this browser today. Closing the pop-up with picks still open leaves
 *  the pill behind (it shrinks into it), so the picks stay one tap away until the user
 *  answers them or waves the pill away. */
export function showPill({ left, memory, off }) {
  return !off && left > 0 && !memory?.dismissed
}

// --- What this browser remembers about today ----------------------------------------------

const DAY_FORMAT = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' })

/** Today on Yardbird's clock (America/New_York, like DailyPicks.for_day): '2026-11-18'. */
export function nyDay(now = new Date()) {
  return DAY_FORMAT.format(now)
}

const memoryKey = (user) => `yardbird.picks.${String(user ?? '').toLowerCase()}`

/** What this browser did with `day`'s pop-up: { opened, dismissed } (opened: shown, so
 *  it never opens by itself again that day; dismissed: the pill was waved away). */
export function gateMemory(user, day) {
  try {
    const saved = JSON.parse(localStorage.getItem(memoryKey(user)) ?? 'null')
    if (saved?.day === day) return { opened: Boolean(saved.opened), dismissed: Boolean(saved.dismissed) }
  } catch {
    // Unreadable or blocked storage: as if nothing happened yet today.
  }
  return { opened: false, dismissed: false }
}

/** Remember `patch` ({opened} or {dismissed}) for `day`; an older day is forgotten. */
export function rememberGate(user, day, patch) {
  try {
    const next = { ...gateMemory(user, day), ...patch, day }
    localStorage.setItem(memoryKey(user), JSON.stringify(next))
  } catch {
    // Without storage the pop-up may offer itself again after a reload; nothing breaks.
  }
}

/**
 * The visit that finished the quiz. Right after four questions a second full-screen
 * interruption felt like a wall, before the new user had seen the deck once; so in that
 * visit (this tab's session, on that day) only the pill offers the picks, and the pop-up
 * opens by itself from the next visit on. Onboarding marks it.
 */
const firstVisitKey = (user) => `yardbird.picks.firstvisit.${String(user ?? '').toLowerCase()}`

export function markFirstVisit(user, day = nyDay()) {
  try {
    sessionStorage.setItem(firstVisitKey(user), day)
  } catch {
    // Without storage the pop-up may open on the first visit; nothing breaks.
  }
}

/** Whether `day` is the day this tab's visit finished the quiz (markFirstVisit). */
export function firstVisit(user, day = nyDay()) {
  try {
    return sessionStorage.getItem(firstVisitKey(user)) === day
  } catch {
    return false
  }
}

// --- The picks -------------------------------------------------------------------------------

/** An event the user has not decided on yet: no RSVP, no heart, not Not for me. */
export const undecided = (event) => decisionState(event) === null

/** The day's picks still worth showing: the ones the user has not decided on anywhere. */
export function openPicks(day) {
  return (day?.picks ?? []).filter((pick) => pick?.event && undecided(pick.event))
}

/** The chip on the card: the assistant's own picks for a user it knows; "Popular this
 *  week" for the model-free fallback or a user with nothing to go on yet. */
export function promoChip(day) {
  const personal = day?.mode !== 'fallback' && day?.personalized !== false
  return personal ? { text: 'Picked for you today', sparkle: true } : { text: 'Popular this week', sparkle: false }
}

/** "Pick 2 of 3", for the pager's live region and its dots. */
export function pagerText(index, count) {
  return `Pick ${index + 1} of ${count}`
}

/** The next pick after `from` the user has not decided on (wrapping around), or -1 when
 *  every pick is decided. */
export function nextOpenIndex(picks, from) {
  const n = picks?.length ?? 0
  for (let step = 1; step <= n; step += 1) {
    const i = (from + step) % n
    if (undecided(picks[i].event)) return i
  }
  return -1
}

/** The headcount line when no friend is going: "42 going"; '' at zero. */
export function goingText(event) {
  const n = event?.going_count ?? 0
  return n > 0 ? `${n} going` : ''
}

/** The first DETAILS_CHARS of a description, cut at a word, with an ellipsis. */
export function detailsText(description) {
  const text = String(description ?? '').replace(/\s+/g, ' ').trim()
  if (text.length <= DETAILS_CHARS) return text
  const cut = text.slice(0, DETAILS_CHARS)
  const space = cut.lastIndexOf(' ')
  return `${(space > DETAILS_CHARS * 0.7 ? cut.slice(0, space) : cut).replace(/[\s,.;:–-]+$/, '')}…`
}

/** "Starts in 2 hours" beside "Today · 6:00 PM" says something; "Tomorrow" beside
 *  "Tomorrow · 9:30 AM" does not. The nudge, or '' when the date already says it. */
export function soonText(whenLine, until) {
  if (!until || until === 'Ended') return ''
  if (until === 'Tomorrow' && whenLine.startsWith('Tomorrow')) return ''
  return until
}

/** The words on a decided pick: "Going", "Maybe", "Interested", "Not for me". */
export function stateWords(event) {
  const state = decisionState(event)
  return state ? DECISION_LABELS[state].state : ''
}
