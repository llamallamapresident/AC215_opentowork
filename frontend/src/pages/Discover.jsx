// Discover: the one-card-at-a-time deck, the app's signature surface. The ranked feed
// (Pecking Order) as full-screen cards that snap vertically like Reels. ✕ (a swipe left,
// ArrowLeft) is Not for me and ♥ (a swipe right, ArrowRight) is Interested; both move on
// to the next card, and a short toast above the buttons says what happened and offers
// the next step: "I'll go" after a heart, Undo after Not for me. Simply moving on is
// itself a signal: the card's dwell time goes to /signals, with a `pass` when the user
// looked for a second or a few and left without touching anything (signals.js).
//
// The deck shares the 'feed' list with Catalog (useEventList, loaded with loadFeed), and
// every decision is published on the event bus (decisions.js), so a heart, an RSVP or a
// Not for me made anywhere (Catalog, the daily picks over this page, Chat) shows here
// too. The deck keeps to the undecided: a card decided elsewhere leaves it, while a card
// decided here stays where it is until the next visit, so nothing vanishes under the
// user's thumb. A disliked card stays under an undo overlay until the user leaves.
//
// Each card says why it is here (EventCard.reasons): a footnote under the tags, and a
// tap lists every term of its score with its kind, words and weight. "More" opens the
// full event panel over the deck (?event=<id>, so Back closes it).
//
// Every card stands on the event's art (components/EventArt.jsx: its category's colors,
// pattern and icon, its date in the room above the words), the same art as on every
// other surface; a card with a photo shows it there, over the art, under a gradient
// scrim. Each fact is said once: the art's date stands for the date chip until a photo
// covers it, and the organizer is the line under the title, not also the art's foot.
// The event's own page is in the details sheet, beside More.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { loadFeed, useEventList } from '../useEventList.js'
import { mustGo, notForMe, toggleInterest, undoNotForMe } from '../decisions.js'
import { celebrate } from '../celebrate.js'
import { createLatest, retuneClock, retuneTail } from '../retune.js'
import {
  DECISION_LABELS, categoryLabel, deckWhen, eventPlace, isMultiDay, prettyTag, sourceLabel, tagGroup, underWay,
} from '../format.js'
import { chipLabel } from '../filters.js'
import {
  ArrowDownIcon, BirdIcon, CheckIcon, ChevronRightIcon, ClockIcon, CloseIcon, CompassIcon, FlameIcon,
  HeartIcon, InfoIcon, NotForMeIcon, PeopleIcon, SparkleIcon, StarIcon, UndoIcon, UserIcon,
} from '../components/icons.jsx'
import { recordSignal, useCardSignals } from '../signals.js'
import EventArt from '../components/EventArt.jsx'
import FriendsGoing from '../components/FriendsGoing.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import RefreshNotice from '../components/RefreshNotice.jsx'
import { isModalOpen } from '../components/Modal.jsx'
import '../styles/discover.css'

// When the deck asks the server for its new opinion after decisions (retune.retuneClock):
// after a pause this long, and through a steady run at least every few decisions or
// seconds. The pause batches a quick run of swipes into one call. And how long the
// "tuned" cue stays.
const RETUNE = { quietMs: 2000, maxWaitMs: 5000, everyDecisions: 3 }
const TUNED_CUE_MS = 2200
// How long a decided card takes to fly off before the next one comes up.
const LEAVE_MS = 240
// The deck mounts whole cards only around the one in view: a feed of 250 cards, each
// with its photo, title fitting and dwell tracking, took about a second before the first
// card showed and re-rendered every card on every swipe. The others are art-only
// placeholders of the same size, so scrolling and snapping are unchanged.
const WINDOW_BEHIND = 2
const WINDOW_AHEAD = 3

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

const L = DECISION_LABELS

/** The short name of each reason kind, for a card that carries only `reason` or a term
 *  with no words of its own; an unknown or missing kind gets none. */
export const REASON_LABEL = {
  'for-you': 'For you',
  'people-like-you': 'People like you',
  popular: 'Popular',
  'held-back': 'Held back',
  soon: 'Soon',
  explore: 'Worth a look',
  profile: 'Your profile',
  friends: 'Friends are going',
  ai: 'Picked for you', // an assistant's pick (picks.js)
}
export const reasonLabel = (reason) => REASON_LABEL[reason] ?? null

/** The mark beside each kind of reason: who or what the term comes from. Kinds without
 *  one (held-back, an unknown kind) show none in the why box and the sparkle on the
 *  footnote. */
export const REASON_ICON = {
  'for-you': SparkleIcon,
  'people-like-you': PeopleIcon,
  popular: FlameIcon,
  soon: ClockIcon,
  explore: CompassIcon,
  profile: UserIcon,
  friends: PeopleIcon,
  ai: SparkleIcon,
}
export const reasonIcon = (kind) => REASON_ICON[kind] ?? null

/**
 * What the "Why this is recommended" box lists: the card's score, term by term, as
 * the backend split it (EventCard.reasons, each term with its `weight`, the score points
 * it adds or takes away, and `detail`, where it comes from). Nothing here decides what
 * matters; it only reads the terms. A card from an older backend with only `reason` gets
 * its label alone, and an unknown kind keeps the words the backend wrote, so a new part
 * of the ranking never shows blank.
 */
export function whyLines(event) {
  const reasons = Array.isArray(event?.reasons) ? event.reasons : []
  if (reasons.length > 0) {
    return reasons.map((r) => ({
      kind: r.kind,
      label: r.summary || r.label || reasonLabel(r.kind) || 'Recommended',
      detail: r.detail ?? null,
      weight: typeof r.weight === 'number' ? r.weight : null,
    }))
  }
  const label = reasonLabel(event?.reason)
  return label ? [{ kind: event.reason, label, detail: null, weight: null }] : []
}

/**
 * The why box's order: what pulls the card up (and the variety pass, which has no
 * weight), then what holds it back; `max` is the largest weight, the one the strength
 * dots are measured against. Where lines in a row of one group come from the same place
 * (several "You like …" lines, each "From your hearts and saves …"), that `detail` is
 * said once, under the last of them, as the run's footnote, instead of under every line.
 */
export function whyGroups(lines) {
  const once = (group) =>
    group.map((line, i) =>
      line.detail && group[i + 1]?.detail === line.detail ? { ...line, detail: null } : line,
    )
  const pulling = once(lines.filter((l) => l.weight === null || l.weight > 0))
  const holding = once(lines.filter((l) => l.weight !== null && l.weight < 0))
  const max = Math.max(0, ...lines.map((l) => (l.weight === null ? 0 : Math.abs(l.weight))))
  return { pulling, holding, max }
}

// The term the footnote shows: the first that put the card here (the slot that moved
// it, or the strongest pull), passing over the kinds in `skip` when another term pulls
// too. The newcomer slot ("Something different for you") gives way to a profile pick
// that pulls the card up too: a film the user picked is not "something different". The
// crowd's slot ("Popular on campus") leads: since 2026-11-18 the backend gives it only
// to an event at least three people here saved, so it is the truest one-line why, not a
// small personal pull such as "You like events with food" (review2 P7). Null when nothing
// pulls the card up.
function headlineReason(event, skip = []) {
  const reasons = Array.isArray(event?.reasons) ? event.reasons : []
  if (reasons.length === 0) {
    const label = reasonLabel(event?.reason)
    return label ? { kind: event.reason, text: label } : null
  }
  const pulling = reasons.filter((r) => typeof r.weight !== 'number' || r.weight > 0)
  const open = pulling.filter((r) => !skip.includes(r.kind))
  const lead = open[0]
  const picked = open.find((r) => typeof r.weight === 'number' && r.kind === 'profile')
  const first = lead && lead.kind === 'explore' && typeof lead.weight !== 'number' && picked ? picked : lead ?? pulling[0]
  const text = first && (first.summary || first.label || reasonLabel(first.kind))
  return text ? { kind: first.kind, text } : null
}

/**
 * The footnote under the card's tags: the first term that put the card here (the slot
 * that moved it, or the strongest pull), in the backend's words, except that a profile
 * pick outranks the newcomer slot. Null when nothing pulls it (sort=soonest, or only
 * terms that hold it back). `skip` lists kinds the card already says in its own words
 * (the friends line), so the footnote names the next reason instead, unless that kind is
 * the only pull.
 */
export function whyHeadline(event, skip = []) {
  return headlineReason(event, skip)?.text ?? null
}

/** The kind of the footnote's term, for its icon; null when there is no footnote. */
export function whyHeadlineKind(event, skip = []) {
  return headlineReason(event, skip)?.kind ?? null
}

/** A term's strength as one to three dots against the card's strongest; 0 for the variety
 *  pass, which reorders rather than scores. */
export function whyDots(weight, max) {
  if (weight === null || !max) return 0
  const share = Math.abs(weight) / max
  return share >= 0.67 ? 3 : share >= 0.34 ? 2 : 1
}

/** Title sizes in px, largest first: a long title steps down until it fits, never cut off. */
export const TITLE_SIZES = [40, 35, 31, 27, 24, 21, 19]

/** The first size for which `fits(size)` holds, or the smallest. */
export function fitTitleSize(sizes, fits) {
  for (const size of sizes) {
    if (fits(size)) return size
  }
  return sizes[sizes.length - 1]
}

// The order a card's taxonomy tags are worth reading in: what the event is (its
// subcategories), then perks and cost, then a format that is not the default, then who
// it is for, then the rest of access. In person and the timing tags are left out: most
// events are in person, and the date chip already says when. So is Virtual when the
// where-line already says Online.
const TAG_ORDER = { perks: 1, access: 2, format: 3, audience: 4 }
const FIRST_IN_ACCESS = new Set(['free'])
const UNSAID = new Set(['in-person'])
const SAID_BY_THE_DATE = new Set(['multi-day', 'all-day', 'recurring'])

/**
 * Up to `max` chips for a card, as {key, label}: the taxonomy's names (the same words as
 * the profile and Catalog's filters) when the event has been tagged, else the
 * extractor's tags.
 */
export function deckTags(event, max = 4) {
  const saysOnline = Boolean(event && eventPlace(event)?.online)
  const general = (event?.general_tags ?? [])
    .filter((slug) => tagGroup(slug) && tagGroup(slug) !== 'timing' && !UNSAID.has(slug))
    .filter((slug) => !(slug === 'virtual' && saysOnline))
    .map((slug, i) => {
      const group = tagGroup(slug)
      const rank = group === 'access' && !FIRST_IN_ACCESS.has(slug) ? 5 : TAG_ORDER[group] ?? 6
      return { slug, rank, i }
    })
    .sort((a, b) => a.rank - b.rank || a.i - b.i)
    .map((t) => t.slug)
  const tagged = [...new Set([...(event?.subcategories ?? []), ...general])]
  if (tagged.length > 0) return tagged.slice(0, max).map((slug) => ({ key: slug, label: chipLabel(slug) }))
  return (event?.tags ?? [])
    .filter((tag) => !SAID_BY_THE_DATE.has(tag))
    .slice(0, max)
    .map((tag) => ({ key: tag, label: prettyTag(tag) }))
}

/**
 * One card per happening. Two sources sometimes list the same event (one film posted by
 * both the Gazette and the Film Archive: the same title at the same minute), and the
 * deck would ask about it twice. The first copy in the ranked order stays; Catalog
 * still lists both.
 */
export function oneCopyEach(events) {
  const seen = new Set()
  return events.filter((e) => {
    const key = `${String(e.title ?? '').trim().toLowerCase()}|${Date.parse(e.start_time)}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

/** Decided: hearted, saved as going or Maybe, or turned down. */
export const isDecided = (e) => Boolean(e.liked || (e.rsvp_status && e.rsvp_status !== 'none') || e.dismissed)

/**
 * The deck hides cards the user has already decided on (hearted, saved as going or
 * Maybe, or turned down), wherever that happened: Catalog still lists everything and
 * Social holds the plans, so the deck stays a place for the undecided. Cards touched
 * during this visit stay where they are, so nothing vanishes under the user's thumb;
 * the filter bites on the next load. Merely passed cards may come back: a pass is weak
 * evidence, and the ranking already sinks them.
 */
export function hideDecided(events, actedIds) {
  return events.filter((e) => actedIds.has(e.id) || !isDecided(e))
}

/**
 * A pass is a QUICK look and leave: a full-screen card held for a second or a few
 * with no action, then flicked away. A longer read with no action is reported as
 * dwell only; it is ambiguous at worst and interest at best, and the recommender's
 * dwell feature reads it. Treating every unclicked card as a pass made a twenty-second
 * read count as a strong no. The simulator's reaction model mirrors this window.
 */
export const PASS_MIN_MS = 1000
export const PASS_MAX_MS = 4000
export const isPass = (ms) => ms >= PASS_MIN_MS && ms <= PASS_MAX_MS
const passed = new Set() // event ids already reported as passed this page load

/** The chevron is a toggle: opening the same card closes it. */
export function toggleExpanded(expandedId, id) {
  return expandedId === id ? null : id
}

/** A downward drag on the details sheet closes it, but only when the sheet was already
 *  scrolled to its top: otherwise the gesture is just scrolling the text. */
export function sheetShouldClose(dy, atTop) {
  return atTop && dy > 60
}

/**
 * The deck's toast, the one worded moment after a decision, above the ✕ and ♥ (it
 * belongs to the deck, not the card, so it is still there after the card has flown
 * off): after a heart it offers "I'll go", after I'll go it confirms, after Not for me
 * it offers Undo. A new decision replaces it; taking the decision back (un-heart, Undo)
 * clears it, but only if it is that card's.
 */
export function toastAfter(toast, action) {
  switch (action.type) {
    case 'liked':
    case 'going':
    case 'dismissed':
      return { id: action.id, kind: action.type }
    case 'left': // the decision was taken back
      return toast && toast.id === action.id ? null : toast
    case 'close':
      return null
    default:
      return toast
  }
}

/** How long each toast stays (hovering or focusing it holds it). */
export const TOAST_MS = { liked: 6000, going: 4000, dismissed: 5000 }

const TYPING = 'input, textarea, select, [contenteditable]:not([contenteditable="false"])'
const PRESSABLE = 'button, a[href], [role="button"], [role="link"], summary'

/** The deck's keys, and what each does to the card in view. */
export const DECK_KEYS = {
  ArrowRight: 'like',
  ArrowLeft: 'dislike',
  ArrowDown: 'next',
  ArrowUp: 'previous',
  Enter: 'details',
  Escape: 'close',
}

/**
 * What a key press means to the deck, or null when it is not the deck's to take: while a
 * dialog is open (isModalOpen: the daily picks, the event panel), with a modifier held
 * (browser and system shortcuts, text selection), while typing, Enter on a focused
 * button or link (the browser presses it), a key someone else already handled, or a key
 * aimed at something outside the deck (the top bar's menus). `within` is the deck's
 * element; a key on <body> (after a tap on the card itself) is the deck's.
 */
export function deckKeyAction(e, { modalOpen = false, within = null } = {}) {
  if (modalOpen || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return null
  const action = DECK_KEYS[e.key]
  if (!action) return null
  const target = typeof Element !== 'undefined' && e.target instanceof Element ? e.target : null
  if (target) {
    const page = target === document.body || target === document.documentElement
    if (!page && within && !within.contains(target)) return null
    if (target.closest(TYPING)) return null
    if (e.key === 'Enter' && target.closest(PRESSABLE)) return null
  }
  return action
}

/**
 * The deck itself: the cards one per slide, the decisions, the toast, the sheets, the
 * keyboard. Discover feeds it the ranked feed. `events` is the page's list, already
 * without what the page keeps out; with `hideDecidedCards` the deck also drops what the
 * user has decided on (hideDecided), except cards touched this visit, which `acted` (a
 * Set of ids the page may own) remembers. `onDecision` fires after every like, unlike,
 * going, dislike or undo (Discover's retune); `onActiveId(id, nextId)` reports the card in
 * view (the last card once past the end) and the one after it. `onMore(event)` opens the full details (without it, the
 * card's details offer no "More"). `notice` is a brief cue shown
 * over the card in view, under its chips (Discover's "Tuned for you"); `status` a line
 * shown in the toast's band while no toast is (Discover's failed refresh). `chip(event)`
 * adds a marker to a card's chip row, `end` is the last slide's content, and
 * `empty({ allDecided })` is what shows when no card is left.
 */
export function Deck({
  events, replaceEvent, acted: actedProp, hideDecidedCards = false,
  onDecision, onActiveId, onMore, notice = null, status = null, chip, end, empty,
}) {
  const ownActed = useRef(new Set())
  const acted = actedProp ?? ownActed.current // event ids touched this visit: no pass for these, and they stay in the deck
  const deck = useMemo(
    () => (hideDecidedCards ? hideDecided(events ?? [], acted) : (events ?? [])),
    [events, hideDecidedCards, acted],
  )
  const allDecided = Boolean(events && events.length > 0 && deck.length === 0)

  const wrapRef = useRef(null)
  const deckRef = useRef(null)
  const [active, setActive] = useState(0) // the slide in view
  const activeRef = useRef(0)
  activeRef.current = active
  const activeIdRef = useRef(null) // the card in view, so the deck can keep it in view when others leave
  const [expandedId, setExpandedId] = useState(null)
  const [toast, setToast] = useState(null) // {id, kind: 'liked' | 'going' | 'dismissed'}
  const [leaving, setLeaving] = useState(null) // {id, side} while a decided card flies off
  const leavingRef = useRef(null)
  const timers = useRef(new Set())

  useEffect(() => () => timers.current.forEach(clearTimeout), [])
  function later(fn, ms) {
    const t = setTimeout(() => {
      timers.current.delete(t)
      fn()
    }, ms)
    timers.current.add(t)
  }

  // A card decided elsewhere (the picks over the deck, a Catalog tab) leaves the deck;
  // keep the card in view where it is, rather than letting the slides under it shift.
  // If the card in view is the one that left, what came after it takes its place.
  useLayoutEffect(() => {
    const el = deckRef.current
    const id = activeIdRef.current
    let index = activeRef.current
    if (id != null) {
      const at = deck.findIndex((e) => e.id === id)
      index = at >= 0 ? at : Math.min(index, deck.length)
    }
    index = Math.min(index, deck.length)
    if (el && index !== activeRef.current) {
      el.scrollTo?.({ top: index * el.clientHeight, behavior: 'instant' })
      activeRef.current = index
      setActive(index)
    }
    activeIdRef.current = deck[index]?.id ?? null
  }, [deck])

  useEffect(() => {
    const at = Math.min(active, deck.length - 1)
    onActiveId?.(deck[at]?.id ?? null, deck[at + 1]?.id ?? null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, deck])

  // The toast excuses itself: a missed offer should not nag. Pointing at it or
  // focusing it holds it, so it never vanishes mid-read.
  const [toastHeld, setToastHeld] = useState(false)
  useEffect(() => {
    if (!toast || toastHeld) return undefined
    const t = setTimeout(() => setToast((current) => (current === toast ? null : current)), TOAST_MS[toast.kind] ?? 5000)
    return () => clearTimeout(t)
  }, [toast, toastHeld])
  useEffect(() => {
    if (!toast) setToastHeld(false)
  }, [toast])

  function clearLeaving() {
    leavingRef.current = null
    setLeaving(null)
  }

  function onScroll() {
    const el = deckRef.current
    if (!el) return
    const height = el.clientHeight || 1
    const index = Math.max(0, Math.round(el.scrollTop / height))
    if (index !== activeRef.current) {
      activeRef.current = index
      setActive(index)
    }
    activeIdRef.current = deck[index]?.id ?? null
    // A card that flew off comes back to rest only once it is wholly out of view, so it
    // never glides back in while the deck scrolls away from it.
    const gone = leavingRef.current
    if (gone) {
      const at = deck.findIndex((e) => e.id === gone.id)
      if (at < 0 || Math.abs(el.scrollTop - at * height) >= height - 1) clearLeaving()
    }
  }

  function goTo(index) {
    const el = deckRef.current
    if (!el) return
    const target = Math.max(0, Math.min(index, deck.length))
    el.scrollTo?.({ top: target * el.clientHeight, behavior: reduceMotion() ? 'auto' : 'smooth' })
  }

  function touched(event) {
    acted.add(event.id)
  }

  async function like(event) {
    touched(event)
    if (event.liked) return // a second right-swipe has nothing to add
    replaceEvent(event.id, { ...event, liked: true })
    setToast((t) => toastAfter(t, { type: 'liked', id: event.id }))
    try {
      await toggleInterest(event) // not liked yet -> the like, published to every list
      onDecision?.()
    } catch {
      replaceEvent(event.id, event) // flip the heart back; never an error state here
      setToast((t) => toastAfter(t, { type: 'left', id: event.id }))
    }
  }

  async function unlike(event) {
    touched(event)
    replaceEvent(event.id, { ...event, liked: false })
    setToast((t) => toastAfter(t, { type: 'left', id: event.id }))
    try {
      await toggleInterest(event) // liked -> sends the withdrawing skip
      onDecision?.()
    } catch {
      replaceEvent(event.id, event)
    }
  }

  // From the toast's "I'll go": called inside the click, so mustGo can open the sign-up
  // page before anything awaits.
  async function going(event, burstFrom = null) {
    touched(event)
    try {
      const next = await mustGo(event) // RSVP going + like: it lands in the user's plans
      if (burstFrom?.isConnected) celebrate(burstFrom, 'going')
      replaceEvent(event.id, next)
      setToast((t) => toastAfter(t, { type: 'going', id: event.id }))
      onDecision?.()
    } catch {
      /* the offer stays; pressing again retries */
    }
  }

  async function dislike(event) {
    touched(event)
    setToast((t) => toastAfter(t, { type: 'left', id: event.id }))
    try {
      replaceEvent(event.id, await notForMe(event))
      setToast((t) => toastAfter(t, { type: 'dismissed', id: event.id }))
      onDecision?.()
    } catch {
      /* keep the card as it was */
    }
  }

  async function undo(event, { show = false } = {}) {
    try {
      replaceEvent(event.id, await undoNotForMe(event))
      setToast((t) => toastAfter(t, { type: 'left', id: event.id }))
      // From the toast, the card has scrolled away: bring it back into view.
      if (show) {
        const at = deck.findIndex((e) => e.id === event.id)
        if (at >= 0) goTo(at)
      }
      onDecision?.()
    } catch {
      /* the overlay stays; pressing again retries */
    }
  }

  /**
   * ✕ and ♥, however given (button, swipe, arrow key): the card flies off to that side,
   * the decision is sent, and the next card comes up. ♥ bursts a little confetti from the
   * heart. A second ♥ swipe or a ✕ on a card already turned down only moves on.
   * Only the card already flying off ignores a second press: the next card takes its
   * decision even while the deck is still settling on it, so quick presses are never
   * dropped (the card before has all but left the screen by then).
   */
  function decide(event, index, side, burstFrom = null) {
    if (leavingRef.current?.id === event.id) return // this card is already on its way
    if (side === 'left' && event.dismissed) {
      goTo(index + 1)
      return
    }
    touched(event)
    setToast((t) => toastAfter(t, { type: 'close' }))
    if (side === 'right' && !event.liked && burstFrom) celebrate(burstFrom, 'interested')
    const act = () => {
      if (side === 'right') like(event)
      else dislike(event)
      goTo(index + 1)
    }
    if (reduceMotion()) {
      act()
      return
    }
    leavingRef.current = { id: event.id, side }
    setLeaving(leavingRef.current)
    later(() => {
      act()
      // In case the deck never scrolls (the last slide), the card comes back anyway.
      later(() => {
        if (leavingRef.current?.id === event.id) clearLeaving()
      }, 1500)
    }, LEAVE_MS)
  }

  function expand(event) {
    touched(event)
    setToast(null) // the sheet sits where the toast would
    if (expandedId !== event.id) recordSignal({ event_id: event.id, kind: 'detail', surface: 'deck' })
    setExpandedId(toggleExpanded(expandedId, event.id))
  }

  function more(event) {
    touched(event) // decided in the panel, it stays in the deck like any card decided here
    onMore?.(event)
  }

  const heartOf = (index) => deckRef.current?.children[index]?.querySelector('.deck-action-yes') ?? null

  // The whole deck works from the keyboard: arrows decide and move, Enter toggles details.
  useEffect(() => {
    function onKey(e) {
      const action = deckKeyAction(e, { modalOpen: isModalOpen(), within: wrapRef.current })
      if (!action) return
      const event = deck[active]
      if (action === 'next') goTo(active + 1)
      else if (action === 'previous') goTo(active - 1)
      else if (!event) return // the end slide: nothing to decide on
      else if (action === 'like') decide(event, active, 'right', heartOf(active))
      else if (action === 'dislike') decide(event, active, 'left')
      else if (action === 'details') expand(event)
      else if (expandedId !== null) setExpandedId(null)
      else return // Escape with nothing open is not ours
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deck, active, expandedId])

  if (deck.length === 0) return empty ? empty({ allDecided }) : null

  const toastEvent = toast ? (events ?? []).find((e) => e.id === toast.id) ?? null : null

  return (
    <div className="deck2-wrap" ref={wrapRef}>
      <div className="deck" ref={deckRef} onScroll={onScroll}>
        {deck.map((event, i) => (
          <div className="deck-slide" key={event.id}>
            {(i < active - WINDOW_BEHIND || i > active + WINDOW_AHEAD) && leaving?.id !== event.id ? (
              <div className="deck-card deck2-placeholder" aria-hidden="true">
                <EventArt event={event} photo={false} className="deck-art" />
              </div>
            ) : (
              <DeckCard
                event={event}
                position={i}
                expanded={expandedId === event.id}
                leaving={leaving?.id === event.id ? leaving.side : null}
                acted={acted}
                chip={chip?.(event)}
                onDecide={(side, burstFrom) => decide(event, i, side, burstFrom)}
                onUnlike={unlike}
                onUndo={undo}
                onExpand={expand}
                onCollapse={() => setExpandedId(null)}
                onWhy={() => setToast(null)}
                onMore={onMore ? more : null}
                onNext={() => goTo(i + 1)}
              />
            )}
          </div>
        ))}
        {/* The end of the deck: everything here has been seen. */}
        <div className="deck-slide">
          <div className="deck-card deck-end">
            {end ?? (
              <>
                <BirdIcon size={44} />
                <p className="deck2-end-title">You're all caught up.</p>
                <p className="muted">New events come in every morning.</p>
                <p className="deck2-end-links">
                  <Link to="/catalog" viewTransition>Browse the Catalog →</Link>
                  <Link to="/saved" viewTransition>Your plans →</Link>
                </p>
              </>
            )}
          </div>
        </div>
      </div>
      {/* The toast lives over the deck, framed like a card, so it sits just above the ✕
          and ♥ of whichever card is in view, in a band every card keeps free for it (so
          nothing on the card moves when it comes and goes). One live region, always
          there, so each toast is announced. */}
      <div className="deck2-stage">
        <div className="deck2-stage-card">
          <div className="deck2-notice" role="status">
            {notice}
          </div>
          <div
            className="deck2-toast-slot"
            role="status"
            onPointerEnter={() => setToastHeld(true)}
            onPointerLeave={() => setToastHeld(false)}
            onFocus={() => setToastHeld(true)}
            onBlur={() => setToastHeld(false)}
          >
            {toast && toastEvent && (
              <DeckToast key={`${toast.id}-${toast.kind}`} toast={toast} event={toastEvent} onGo={going} onUndo={(ev) => undo(ev, { show: true })} />
            )}
          </div>
          {status && !(toast && toastEvent) && <div className="deck2-status">{status}</div>}
        </div>
      </div>
    </div>
  )
}

/** The toast's content for each kind. By the time it shows, the card it is about has
 *  flown off and the next one is in view, so it names its event (cut to fit): "I'll go"
 *  must never read as being about the card underneath. */
function DeckToast({ toast, event, onGo, onUndo }) {
  const goRef = useRef(null)
  const what = (state) => (
    <span className="deck2-toast-what">
      {state}
      <span className="deck2-toast-title"> · {event.title}</span>
    </span>
  )
  if (toast.kind === 'liked') {
    return (
      <div className="deck2-toast">
        <span className="deck2-toast-text deck2-toast-liked">
          <HeartIcon filled size={14} />
          {what(L.liked.state)}
        </span>
        <button
          type="button"
          ref={goRef}
          className="deck2-toast-btn deck2-toast-go"
          onClick={() => onGo(event, goRef.current)}
        >
          <CheckIcon size={13} />
          {event.rsvp_url ? `${L.going.action} · RSVP ↗` : L.going.action}
        </button>
        <Link className="deck2-toast-link deck2-toast-optional" to="/saved" viewTransition>
          My plans →
        </Link>
      </div>
    )
  }
  if (toast.kind === 'going') {
    return (
      <div className="deck2-toast">
        <span className="deck2-toast-text deck2-toast-going">
          <CheckIcon size={14} />
          {what(L.going.state)}
        </span>
        <Link className="deck2-toast-link" to="/saved" viewTransition>
          My plans →
        </Link>
      </div>
    )
  }
  return (
    <div className="deck2-toast">
      <span className="deck2-toast-text">
        <NotForMeIcon size={13} />
        {what(L.dismissed.state)}
      </span>
      <button type="button" className="deck2-toast-btn" onClick={() => onUndo(event)}>
        <UndoIcon size={14} />
        Undo
      </button>
    </div>
  )
}

// Multi-day events read poorly as a single swipe (Catalog keeps them in their own
// strip), and a happening listed twice is one card.
const deckList = (list) => oneCopyEach(list.filter((e) => !isMultiDay(e)))

// The ids the deck shows, in order, as one string to compare.
const shownOrder = (list, acted) => hideDecided(deckList(list), acted).map((e) => e.id).join()

// The "Tuned for you" cue says the recommender is listening; said after every swipe it
// is noise. Once when the order first moves, then at most this often.
const TUNED_EVERY_MS = 90_000

export default function Discover() {
  const { events, error, refreshFailed, retrying: reloading, reload, replaceEvent, setList } = useEventList('feed', loadFeed)
  const acted = useRef(new Set()) // event ids touched this visit (the Deck adds to it; the retune reads it)
  // Decided cards belong to Social's plans (the Deck hides them), so the deck is the
  // rest of deckList in the backend's ranked order.
  const deckEvents = useMemo(() => deckList(events ?? []), [events])
  const [tuned, setTuned] = useState(false) // the "✦ Tuned for you" cue, briefly
  const lastTuned = useRef(-Infinity) // when the cue last showed
  const [retrying, setRetrying] = useState(null) // null | 'loading' | 'failed'
  const panel = useOpenEvent(events)
  const [, setParams] = useSearchParams()

  // What the retune reads when its timer fires (state captured at schedule time is stale).
  const eventsRef = useRef(events)
  eventsRef.current = events
  const activeIdRef = useRef(null)
  const nextIdRef = useRef(null) // the card after the one in view: it may be scrolling in already
  const retuneTimer = useRef(null)
  const clock = useRef(retuneClock(RETUNE))
  const latest = useRef(createLatest())

  // After decisions, ask the server for its new opinion (at the cadence of RETUNE) and
  // let it rearrange only the cards the user has not reached or touched (retune.js), with
  // the server's fresh copy of each (its reasons, friends and counts follow its new
  // place). The card after the one in view stays too: it may already be sliding in, and
  // a card swapped mid-slide is the jarring jump this must never make. The cue shows only
  // when something actually moved, so the recommender is seen working, never claimed to,
  // and not after every swipe (TUNED_EVERY_MS).
  function scheduleRetune() {
    clearTimeout(retuneTimer.current)
    retuneTimer.current = setTimeout(async () => {
      clock.current.fired()
      const stamp = latest.current.begin()
      let fresh
      try {
        fresh = await loadFeed() // decisions published meanwhile are already applied
      } catch {
        return // signals and actions already landed; the next visit re-ranks anyway
      }
      if (!latest.current.isCurrent(stamp)) return // a newer retune superseded this one
      const list = eventsRef.current ?? []
      const next = nextIdRef.current
      const keepTo = next != null && list.some((e) => e.id === next) ? next : activeIdRef.current
      const { order, changed } = retuneTail(list, fresh, keepTo, acted.current, isMultiDay)
      if (order.every((e, i) => e === list[i])) return
      setList(order)
      // Only what the deck shows counts as moving: cards it hides (decided before this
      // visit, multi-day) may trade places unseen.
      const now = Date.now()
      if (changed && shownOrder(order, acted.current) !== shownOrder(list, acted.current) && now - lastTuned.current >= TUNED_EVERY_MS) {
        lastTuned.current = now
        setTuned(true)
      }
    }, clock.current.decided(Date.now()))
  }

  useEffect(() => () => clearTimeout(retuneTimer.current), [])

  useEffect(() => {
    if (!tuned) return undefined
    const t = setTimeout(() => setTuned(false), TUNED_CUE_MS)
    return () => clearTimeout(t)
  }, [tuned])

  function retry() {
    setRetrying('loading')
    loadFeed().then(
      (list) => {
        setList(list)
        setRetrying(null)
      },
      () => setRetrying('failed'),
    )
  }

  // The full panel over the deck. In the URL, so Back closes it.
  function openPanel(event) {
    setParams((next) => {
      next.set('event', String(event.id))
      return next
    })
  }

  return (
    <div className="deck-page">
      {/* The page title exists for the transition and screen readers; the deck is the page. */}
      <h1 className="sr-only" style={{ viewTransitionName: 'page-title-discover', viewTransitionClass: 'page-title' }}>
        Discover
      </h1>
      {!events && !error && <DeckSkeleton />}
      {!events && error && (
        <div className="deck-empty deck2-state fade-in" role="alert">
          <BirdIcon size={44} />
          <p className="deck2-state-title">We couldn't load your feed.</p>
          <p className="muted">
            {retrying === 'failed' ? 'Still no luck. Check your connection and try again in a moment.' : 'Check your connection, then try again.'}
          </p>
          <button type="button" className="btn" onClick={retry} disabled={retrying === 'loading'}>
            {retrying === 'loading' ? 'Trying…' : 'Try again'}
          </button>
        </div>
      )}
      {events && (
        <Deck
          events={deckEvents}
          replaceEvent={replaceEvent}
          acted={acted.current}
          hideDecidedCards
          onDecision={scheduleRetune}
          onActiveId={(id, nextId) => {
            activeIdRef.current = id
            nextIdRef.current = nextId
          }}
          onMore={openPanel}
          // The order ahead just changed to follow the user's decisions. Brief, factual.
          notice={tuned ? <span className="deck-tuned deck2-tuned">✦ Tuned for you</span> : null}
          // The deck from earlier is on screen but the refresh failed: say so in the band
          // every card keeps free above its buttons (nothing on the card is covered, and
          // nothing moves), with a way to try again.
          status={refreshFailed ? <RefreshNotice onRetry={reload} retrying={reloading} /> : null}
          empty={({ allDecided }) => (
            <div className="deck-empty deck2-state fade-in">
              <BirdIcon size={44} />
              {allDecided ? (
                <>
                  <p className="deck2-state-title">You've decided on everything here.</p>
                  <p className="deck2-end-links">
                    <Link to="/saved" viewTransition>Your plans →</Link>
                    <Link to="/catalog" viewTransition>Browse the Catalog →</Link>
                  </p>
                </>
              ) : (
                <>
                  <p className="deck2-state-title">Nothing upcoming right now.</p>
                  <p className="muted">New events come in every morning. Check back soon.</p>
                </>
              )}
            </div>
          )}
        />
      )}
      <EventPanel
        variant="overlay"
        open={panel.isOpen && events !== null}
        event={panel.event}
        onChange={(next) => next && replaceEvent(next.id, next)}
        onClose={panel.close}
      />
    </div>
  )
}

/** While the feed loads: one card's shape, so nothing jumps when the real one lands. */
function DeckSkeleton() {
  return (
    <div className="deck" aria-busy="true" aria-label="Loading events">
      <div className="deck-slide">
        <div className="deck-card deck2-skeleton" aria-hidden="true">
          <span className="deck2-bone deck2-bone-chip" />
          <span className="deck2-bone deck2-bone-title" />
          <span className="deck2-bone deck2-bone-title deck2-bone-short" />
          <span className="deck2-bone deck2-bone-line" />
          <span className="deck2-bone deck2-bone-tags" />
          <span className="deck2-bone-actions">
            <i />
            <i />
          </span>
        </div>
      </div>
    </div>
  )
}

// How far a horizontal drag must go to count as a decision.
const COMMIT_PX = 80

// The corner chip once the event is in the user's plans, in DECISION_LABELS' words.
const STATUS_CHIP = {
  going: { label: L.going.state, Icon: CheckIcon },
  interested: { label: L.interested.state, Icon: StarIcon },
}

function DeckCard({
  event, position, expanded, leaving, acted, chip = null,
  onDecide, onUnlike, onUndo, onExpand, onCollapse, onWhy, onMore, onNext,
}) {
  const ref = useRef(null)
  const heartRef = useRef(null)
  const whyRef = useRef(null)
  const whyTriggerRef = useRef(null)
  const [drag, setDrag] = useState(null) // {startX, startY, dx, horizontal} while the pointer is down
  const [photo, setPhoto] = useState('none') // 'none' | 'loaded' | 'broken'
  const [why, setWhy] = useState(false) // the "Why this is recommended" box
  const sheetDrag = useRef(null) // {startY, atTop} while a pointer is down on a sheet
  const moved = useRef(false) // the pointer travelled: that press was a drag, not a tap
  const titleRef = useRef(null)
  const topRef = useRef(null)
  const bodyRef = useRef(null)
  const frameRef = useRef(null)

  // A long title steps its font down until the whole of it fits its share of the card
  // (less with a photo, which needs the room), never larger than suits the card's width,
  // rather than being cut off. Then the photo's frame takes exactly the room between the
  // chips and the words, so neither ever sits on the other: the chips wrap to two rows
  // on a phone, and a title can run to four lines. Refitted when the card changes size.
  useLayoutEffect(() => {
    const title = titleRef.current
    const card = ref.current
    if (!title || !card) return undefined
    function placeFrame() {
      const frame = frameRef.current
      const top = topRef.current
      const body = bodyRef.current
      if (!top || !body) return
      const from = top.offsetTop + top.offsetHeight + 10
      const room = body.offsetTop - 14 - from
      // The art's date and source take the same room (styles.css .deck-art).
      card.style.setProperty('--deck-room-top', `${from}px`)
      card.style.setProperty('--deck-room-h', `${Math.max(0, room)}px`)
      if (!frame) return
      frame.style.top = `${from}px`
      frame.style.height = `${Math.max(0, room)}px`
      frame.style.visibility = room < 80 ? 'hidden' : '' // a sliver of poster helps no one; the blurred copy stays
    }
    function fit() {
      const budget = Math.max(96, card.clientHeight * (event.image_url ? 0.27 : 0.32))
      const sizes = TITLE_SIZES.filter((px) => px <= Math.max(card.clientWidth * 0.1, TITLE_SIZES.at(-1)))
      const size = fitTitleSize(sizes, (px) => {
        title.style.fontSize = `${px}px`
        return title.scrollHeight <= budget
      })
      title.style.fontSize = `${size}px`
      placeFrame()
    }
    fit()
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(fit) : null
    observer?.observe(card)
    // The words and the chips can change height while the card does not (a status or
    // the Tuned chip arriving, the chips wrapping, a friend's line): the frame follows
    // them, so the title never runs onto the photo.
    const follow = typeof ResizeObserver === 'function' ? new ResizeObserver(placeFrame) : null
    if (topRef.current) follow?.observe(topRef.current)
    if (bodyRef.current) follow?.observe(bodyRef.current)
    return () => {
      observer?.disconnect()
      follow?.disconnect()
    }
  }, [event.title, event.image_url])

  // One sheet at a time: opening the details (button, Enter, a tap on the title) closes the why.
  useEffect(() => {
    if (expanded) setWhy(false)
  }, [expanded])

  // Escape closes the why box, as it closes the details; focus goes back to the
  // footnote that opened it. Never while a dialog is open over the deck.
  useEffect(() => {
    if (!why) return undefined
    const onKey = (e) => {
      if (e.key !== 'Escape' || isModalOpen()) return
      closeWhy({ refocus: true })
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [why])

  // The box takes focus as it opens, so a screen reader reads it and Tab walks it.
  useEffect(() => {
    if (why) whyRef.current?.focus({ preventScroll: true })
  }, [why])

  function closeWhy({ refocus = false } = {}) {
    setWhy(false)
    if (refocus && ref.current?.contains(document.activeElement)) whyTriggerRef.current?.focus({ preventScroll: true })
  }

  function toggleWhy() {
    if (!why && expanded) onCollapse()
    if (!why) onWhy?.()
    setWhy(!why)
  }

  // The pointer handlers both sheets share: the sheet scrolls, so a press on it must not
  // start a card swipe, and a downward drag from the top of its scroll closes it.
  function sheetHandlers(close) {
    return {
      onPointerDown: (e) => {
        e.stopPropagation()
        sheetDrag.current = { startY: e.clientY, atTop: e.currentTarget.scrollTop === 0 }
      },
      onPointerUp: (e) => {
        const start = sheetDrag.current
        sheetDrag.current = null
        if (start && sheetShouldClose(e.clientY - start.startY, start.atTop)) close()
      },
    }
  }

  // Impression and dwell for this card; a quick look (isPass) with no action at all
  // becomes a pass, once per card. Judged on the whole look at the card this visit,
  // every stretch added up: a card read for a minute is not a pass because one of the
  // times it came back into view was short. Only when the card scrolls away (onExit
  // never fires for a hidden tab or a re-render) and not for a card decided or opened.
  // The clock stops while a dialog covers the deck (signals.js).
  useCardSignals(ref, {
    eventId: event.id,
    surface: 'deck',
    position,
    onExit: (ms, total) => {
      if (isPass(total) && !passed.has(event.id) && !acted.has(event.id) && !document.hidden && !event.dismissed) {
        passed.add(event.id)
        recordSignal({ event_id: event.id, kind: 'pass', surface: 'deck', position })
      }
    },
  })

  // Hand-rolled swipe: horizontal drags are ours (the deck keeps vertical scrolling via
  // touch-action: pan-y). A drag past COMMIT_PX flies the card off and decides.
  function onPointerDown(e) {
    moved.current = false
    if (event.dismissed || leaving || e.button > 0) return
    setDrag({ startX: e.clientX, startY: e.clientY, dx: 0, horizontal: false })
  }

  function onPointerMove(e) {
    if (!drag) return
    const dx = e.clientX - drag.startX
    const dy = e.clientY - drag.startY
    if (Math.abs(dx) > 6 || Math.abs(dy) > 6) moved.current = true
    const horizontal = drag.horizontal || (Math.abs(dx) > 12 && Math.abs(dx) > Math.abs(dy) * 1.2)
    if (horizontal) ref.current?.setPointerCapture?.(e.pointerId)
    setDrag({ ...drag, dx: horizontal ? dx : 0, horizontal })
  }

  function onPointerUp() {
    if (!drag) return
    const { dx, horizontal } = drag
    setDrag(null)
    if (!horizontal || Math.abs(dx) < COMMIT_PX) return // snap back (CSS transition)
    onDecide(dx > 0 ? 'right' : 'left', dx > 0 ? heartRef.current : null)
  }

  // A tap on the card: outside an open sheet it closes the sheet; on the title area it
  // opens the details, since the card's own words are where people look for more.
  // A press that turned into a drag or a swipe is not a tap.
  function onCardClick(e) {
    if (moved.current) return
    if (why) {
      if (!e.target.closest('.deck-why, .deck-why-trigger')) setWhy(false)
      return
    }
    if (expanded) {
      if (e.target.closest('.deck-details, .deck-actions, .deck-side, .deck-top, a, button')) return
      onCollapse()
      return
    }
    if (e.target.closest('.deck-body') && !e.target.closest('a, button')) onExpand(event)
  }

  const place = eventPlace(event)
  const organizer = event.organizer ?? sourceLabel(event.source_id)
  // "Harvard Art Museums · Harvard Art Museums" says nothing twice: the place only when it adds something.
  const placeName = place && place.name.trim().toLowerCase() !== String(organizer ?? '').trim().toLowerCase() ? place.name : null
  const tags = deckTags(event)
  const status = STATUS_CHIP[event.rsvp_status]
  const when = deckWhen(event)
  // Already under way: a chip says so beside the date ("Started 25 min ago"); the date
  // chip keeps the times, so the cue's own "until …" is left off.
  const live = underWay(event)?.split(' · ')[0] ?? null
  const lines = whyLines(event)
  const groups = whyGroups(lines)
  const friends = (event.friends_going ?? []).length
  // The friends line above already says who is going; the footnote names the next reason.
  const said = friends > 0 ? ['friends'] : []
  const headline = whyHeadline(event, said)
  const HeadIcon = reasonIcon(whyHeadlineKind(event, said)) ?? SparkleIcon
  const hasPhoto = photo === 'loaded'
  const style = drag?.horizontal && drag.dx
    ? { transform: `translateX(${drag.dx}px) rotate(${drag.dx / 24}deg)`, transition: 'none' }
    : undefined

  return (
    <article
      ref={ref}
      className={[
        'deck-card',
        leaving ? `deck-leave-${leaving}` : '',
        event.dismissed ? 'deck-card-dismissed' : '',
        hasPhoto ? 'deck-card-photo' : '',
      ].filter(Boolean).join(' ')}
      style={style}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={() => setDrag(null)}
      onClick={onCardClick}
      aria-label={event.title}
    >
      {/* The event's art is the fallback and the loading state; the photo (below) covers
          it once it actually arrives, so there is never an empty card. */}
      <EventArt event={event} photo={false} className="deck-art" />
      {/* The poster at its own aspect ratio over a blurred copy of itself: nothing is
          stretched, and its frame stops above the title block (placeFrame), so card text
          never sits on text baked into the image. Loaded at once: only the cards around
          the one in view are mounted. */}
      {event.image_url && photo !== 'broken' && (
        <>
          <img className="deck-photo-backdrop" src={event.image_url} alt="" aria-hidden="true" draggable="false" decoding="async" />
          <span className="deck-photo-frame" ref={frameRef}>
            <img
              className="deck-photo"
              src={event.image_url}
              alt=""
              decoding="async"
              draggable="false"
              onLoad={() => setPhoto('loaded')}
              onError={() => setPhoto('broken')}
            />
          </span>
        </>
      )}
      {/* The scrim keeps the title readable over a photo; over art it just deepens the base. */}
      <span className="deck-scrim" aria-hidden="true" />

      <header className="deck-top" ref={topRef}>
        <span className="deck-chips">
          {/* The art already prints the date and time as its poster: the chip is for a
              photo, which covers the art. */}
          {hasPhoto && (
            <span className="deck-when">
              <span className="deck-cal" aria-hidden="true"><b>{when.tile.month}</b>{when.tile.day}</span>
              {when.line}
            </span>
          )}
          {!hasPhoto && <span className="sr-only">{when.line}</span>}
          {live && (
            <span className={`deck2-live${live === 'Ended' ? ' deck2-live-ended' : ''}`}>
              <i aria-hidden="true" />
              {live}
            </span>
          )}
          {event.category && <span className="deck-kind">{categoryLabel(event.category)}</span>}
          {status && (
            <span className={`deck-status deck-status-${event.rsvp_status}`}>
              <status.Icon size={13} />
              {status.label}
            </span>
          )}
          {chip}
        </span>
      </header>

      <div className="deck-body" ref={bodyRef}>
        <h2 className="deck-title" ref={titleRef}>{event.title}</h2>
        <p className="deck-where">
          {organizer}
          {placeName && <> · {placeName}</>}
        </p>
        {/* Who is going: friends by face and name, else the headcount. Friends see each
            other's Going only (a Maybe stays private). */}
        {(friends > 0 || event.going_count > 0) && (
          <p className="deck2-social">
            {friends > 0 ? (
              <FriendsGoing event={event} className="deck2-friends" />
            ) : (
              <span className="deck2-going">
                <PeopleIcon size={15} />
                {event.going_count} going
              </span>
            )}
          </p>
        )}
        {tags.length > 0 && (
          <ul className="deck-tags" aria-label="Tags">
            {tags.map((tag) => (
              <li key={tag.key} className="tag">{tag.label}</li>
            ))}
          </ul>
        )}
        {/* Why it is here, as a footnote under everything else: a minor detail, not a
            headline. A tap lists every reason. */}
        {headline && lines.length > 0 && (
          <button
            type="button"
            ref={whyTriggerRef}
            className={`deck-why-trigger deck2-why-trigger${why ? ' on' : ''}`}
            aria-expanded={why}
            aria-label={`Why this is recommended: ${headline}`}
            onClick={(e) => {
              e.stopPropagation()
              toggleWhy()
            }}
          >
            <HeadIcon size={12} />
            <span className="deck2-why-text">{headline}</span>
            <ChevronRightIcon size={11} />
          </button>
        )}
      </div>

      {/* The two decisions in the middle, icons only; details and the next card in the
          corners, smaller. All above the sheets, so the info button can always close what
          it opened. */}
      <button
        type="button"
        className={`deck-action deck-action-small deck2-tap deck-side deck-side-left${expanded ? ' on' : ''}`}
        aria-label={expanded ? 'Hide details' : 'Show details'}
        title={expanded ? 'Hide details' : 'Details'}
        aria-expanded={expanded}
        onClick={() => {
          setWhy(false)
          onExpand(event)
        }}
      >
        <InfoIcon size={19} />
      </button>
      <button
        type="button"
        className="deck-action deck-action-small deck2-tap deck-side deck-side-right"
        aria-label="Next event"
        title="Next event"
        onClick={onNext}
      >
        <ArrowDownIcon size={19} />
      </button>
      <div className="deck-actions">
        <button
          type="button"
          className="deck-action deck-action-no"
          aria-label={L.dismissed.action}
          title={L.dismissed.action}
          onClick={() => onDecide('left')}
        >
          <NotForMeIcon size={22} />
        </button>
        <button
          type="button"
          ref={heartRef}
          className={`deck-action deck-action-yes${event.liked ? ' on' : ''}`}
          aria-label={L.liked.action}
          title={event.liked ? `${L.liked.state} · press to take it back` : L.liked.action}
          aria-pressed={Boolean(event.liked)}
          onClick={() => (event.liked ? onUnlike(event) : onDecide('right', heartRef.current))}
        >
          <HeartIcon filled={Boolean(event.liked)} size={22} />
        </button>
      </div>

      {expanded && (
        <div className="deck-details" {...sheetHandlers(onCollapse)}>
          <p className="deck-detail-title">{event.title}</p>
          {place && (
            <p className="deck-detail-fact">
              {place.href ? (
                <a
                  href={place.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => recordSignal({ event_id: event.id, kind: 'link', surface: 'deck', position })}
                >
                  {place.name}
                  {place.address ? ` · ${place.address}` : ''} ↗
                </a>
              ) : (
                <>{place.name}</>
              )}
            </p>
          )}
          {event.description ? <p>{event.description}</p> : <p className="muted">No description. Try the event page.</p>}
          {/* The full panel (the decisions, calendar buttons, every tag), over the deck,
              and the event's own page (no longer a corner button on the card). */}
          {(onMore || event.source_url) && (
            <p className="deck-detail-more">
              {onMore && (
                <button type="button" className="deck2-more" onClick={() => onMore(event)}>
                  More →
                </button>
              )}
              {event.source_url && (
                <a
                  className="deck2-more deck2-source"
                  href={event.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => {
                    acted.add(event.id)
                    recordSignal({ event_id: event.id, kind: 'link', surface: 'deck', position })
                  }}
                >
                  Event page ↗
                </a>
              )}
            </p>
          )}
        </div>
      )}

      {/* Why this is recommended: a small box just above the footnote, one line per term
          of the card's score, strongest pull first, then what holds it back; each with
          its kind's mark, its words, where it comes from, and one to three dots for its
          weight. The x closes it, as do a tap outside, the footnote again, and Escape. */}
      {why && lines.length > 0 && (
        <div
          className="deck-why deck2-why"
          role="dialog"
          aria-label="Why this is recommended"
          tabIndex={-1}
          ref={whyRef}
          onPointerDown={(e) => e.stopPropagation()}
        >
          <div className="deck-why-head">
            <span>Why this is recommended</span>
            <button
              type="button"
              className="deck-why-close"
              aria-label="Close"
              onClick={(e) => {
                e.stopPropagation()
                closeWhy({ refocus: true })
              }}
            >
              <CloseIcon size={14} />
            </button>
          </div>
          <ul className="deck-why-list">
            {[...groups.pulling, ...groups.holding].map((line, i) => (
              <WhyRow key={i} line={line} max={groups.max} />
            ))}
          </ul>
        </div>
      )}

      {event.dismissed && (
        <div className="deck-undo-overlay">
          <NotForMeIcon size={34} />
          <button type="button" className="deck-action" aria-label={`Undo ${L.dismissed.action}`} onClick={() => onUndo(event)}>
            <UndoIcon size={22} />
          </button>
        </div>
      )}
    </article>
  )
}

/** One term of the score: + or - (a sparkle for the variety pass), the mark of its kind,
 *  its words with where they come from beneath, and one to three dots for how much it
 *  weighs against the card's strongest term. */
function WhyRow({ line, max }) {
  const held = line.weight !== null && line.weight < 0
  const dots = whyDots(line.weight, max)
  const Icon = reasonIcon(line.kind)
  return (
    <li className={`deck-why-item deck2-why-item${held ? ' held' : ''}`}>
      <span className="deck-why-sign" aria-hidden="true">{line.weight === null ? '✦' : held ? '−' : '+'}</span>
      <span className="deck2-why-icon" aria-hidden="true">{Icon && <Icon size={13} />}</span>
      <span className="deck2-why-words">
        <span className="deck-why-label">
          {line.label}
          {dots > 0 && <span className="sr-only"> ({held ? 'against' : ['', 'light', 'medium', 'strong'][dots]})</span>}
        </span>
        {line.detail && <span className="deck2-why-detail">{line.detail}</span>}
      </span>
      {dots > 0 ? (
        <span className="deck-why-dots" aria-hidden="true">
          {[1, 2, 3].map((d) => <i key={d} className={d <= dots ? 'on' : ''} />)}
        </span>
      ) : <span />}
    </li>
  )
}
