// Discover: the one-card-at-a-time deck, the app's signature surface. The ranked feed
// as full-screen cards that snap vertically like Reels; a swipe right (or the heart) is
// a like, a swipe left (or the cross) is Not for me, and simply moving on is itself a
// signal: the card's dwell time goes to /signals, with a `pass` when the user looked
// for a second or more and left without touching anything (signals.js). The primary
// actions are icon-only by design; the one worded moment is the RSVP bar that follows
// a heart, because "save it to My list as going" cannot be said with an icon.
//
// The deck shares the 'feed' list with Catalog (useEventList), so likes, dislikes and
// RSVPs made here are already reflected there and on My list. A disliked card stays in
// the deck under an undo overlay until the user leaves, like Catalog's "Not for me".
//
// Cards without an image (most of them) get deterministic aurora art seeded by the
// event (art.js); cards with one get the photo under a gradient scrim.
//
// The deck itself (Deck, below) is shared: AI Recommendations (pages/Scout.jsx) shows the
// day's picks as the same cards, with a marker on each and the model's reason as the why.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../api.js'
import { useEventList } from '../useEventList.js'
import { mustGo, notForMe, toggleInterest, undoNotForMe } from '../decisions.js'
import { celebrate } from '../celebrate.js'
import { aurora } from '../art.js'
import { createLatest, retuneTail } from '../retune.js'
import { deckWhen, eventPlace, initials, isMultiDay, prettySourceId, prettyTag } from '../format.js'
import {
  ArrowDownIcon, BirdIcon, CheckIcon, ChevronRightIcon, CloseIcon, ExternalLinkIcon, HeartIcon, InfoIcon,
  SparkleIcon, StarIcon, UndoIcon,
} from '../components/icons.jsx'
import { recordSignal, useCardSignals } from '../signals.js'
import SourceBadge from '../components/SourceBadge.jsx'

// How long after a decision the deck asks the server for its new opinion, and how
// long the "tuned" cue stays. The delay batches a quick run of swipes into one call.
const RETUNE_DELAY_MS = 2000
const TUNED_CUE_MS = 2200

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

/** The short name of each reason kind; an unknown or missing reason gets none. */
export const REASON_LABEL = {
  'for-you': 'For you',
  'people-like-you': 'People like you',
  popular: 'Popular',
  'held-back': 'Held back',
  soon: 'Soon',
  explore: 'Worth a look',
  ai: 'Picked for you', // the AI Recommendations deck (pages/Scout.jsx, picks.js)
}
export const reasonLabel = (reason) => REASON_LABEL[reason] ?? null

/**
 * What the "Why this is recommended" sheet lists: the card's score, term by term, as
 * the backend split it (EventCard.reasons, each term with its `weight`, the score points
 * it adds or takes away). Nothing here decides what matters; it only reads the terms. A
 * card from an older backend with only `reason` gets its label alone, and an unknown
 * kind keeps the words the backend wrote, so a new part of the ranking never shows blank.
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
 * dots are measured against.
 */
export function whyGroups(lines) {
  const pulling = lines.filter((l) => l.weight === null || l.weight > 0)
  const holding = lines.filter((l) => l.weight !== null && l.weight < 0)
  const max = Math.max(0, ...lines.map((l) => (l.weight === null ? 0 : Math.abs(l.weight))))
  return { pulling, holding, max }
}

/**
 * The footnote under the card's tags: the first term that put the card here (the
 * variety pass, or the strongest pull), in the backend's words. Null when nothing pulls
 * it (sort=soonest, or only terms that hold it back).
 */
export function whyHeadline(event) {
  const reasons = Array.isArray(event?.reasons) ? event.reasons : []
  if (reasons.length === 0) return reasonLabel(event?.reason)
  const first = reasons.find((r) => typeof r.weight !== 'number' || r.weight > 0)
  return first ? first.summary || first.label || reasonLabel(first.kind) : null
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

/**
 * The deck hides cards the user has already decided on (hearted, or saved as going
 * or interested): Catalog still lists everything and My list holds the decisions,
 * so the deck stays a place for the undecided. Cards touched during this visit stay
 * where they are, so nothing vanishes under the user's thumb; the filter bites on
 * the next load. Merely passed cards may come back: a pass is weak evidence, and
 * the ranking already sinks them.
 */
export function hideDecided(events, actedIds) {
  return events.filter((e) => actedIds.has(e.id) || !(e.liked || (e.rsvp_status && e.rsvp_status !== 'none')))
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
 * The RSVP bar after a heart: offer "I'll Go!" once per like, confirm once saved,
 * and never resurface on its own (scrolling back to a hearted card shows the
 * persistent status chip instead, not the bar).
 */
export function barAfter(bar, action) {
  switch (action.type) {
    case 'liked':
      return { id: action.id, phase: 'offer' }
    case 'going':
      return { id: action.id, phase: 'saved' }
    case 'left': // the like or the card was taken back
      return bar && bar.id === action.id ? null : bar
    case 'dismiss':
      return null
    default:
      return bar
  }
}

/**
 * The deck itself: the cards one per slide, the decisions, the sheets, the keyboard.
 * Discover feeds it the ranked feed; AI Recommendations (pages/Scout.jsx) feeds it the
 * day's picks. `events` is the page's list, already without what the page keeps out;
 * with `hideDecidedCards` the deck also drops what the user has decided on
 * (hideDecided), except cards touched this visit, which `acted` (a Set of ids the page
 * may own) remembers. `onDecision` fires after every like, unlike, going, dislike or
 * undo (Discover's retune); `onActiveIndex` reports the slide in view. `chip(event)`
 * adds a marker to a card's chip row, `end` is the last slide's content, and
 * `empty({ allDecided })` is what shows when no card is left.
 */
export function Deck({
  events, replaceEvent, acted: actedProp, hideDecidedCards = false,
  onDecision, onActiveIndex, chip, end, empty,
}) {
  const ownActed = useRef(new Set())
  const acted = actedProp ?? ownActed.current // event ids touched this visit: no pass for these, and they stay in the deck
  const deck = useMemo(
    () => (hideDecidedCards ? hideDecided(events ?? [], acted) : (events ?? [])),
    [events, hideDecidedCards, acted],
  )
  const allDecided = Boolean(events && events.length > 0 && deck.length === 0)

  const deckRef = useRef(null)
  const [active, setActive] = useState(0)
  const [expandedId, setExpandedId] = useState(null)
  const [bar, setBar] = useState(null) // the RSVP bar: {id, phase: 'offer'|'saved'}

  // The bar excuses itself: a missed offer should not nag.
  useEffect(() => {
    if (!bar) return undefined
    const t = setTimeout(() => setBar((b) => barAfter(b, { type: 'dismiss' })), bar.phase === 'offer' ? 6000 : 4000)
    return () => clearTimeout(t)
  }, [bar])

  function onScroll() {
    const el = deckRef.current
    if (!el) return
    const index = Math.max(0, Math.round(el.scrollTop / el.clientHeight))
    setActive(index)
    onActiveIndex?.(index)
  }

  function advance(from) {
    const next = deckRef.current?.children[from + 1]
    next?.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth' })
  }

  function touched(event) {
    acted.add(event.id)
  }

  async function like(event, burstFrom = null) {
    touched(event)
    if (event.liked) return // a second right-swipe has nothing to add
    replaceEvent(event.id, { ...event, liked: true })
    setBar((b) => barAfter(b, { type: 'liked', id: event.id }))
    try {
      await api.recordInteraction(event.id, 'like')
      if (burstFrom) celebrate(burstFrom, 'going')
      onDecision?.()
    } catch {
      replaceEvent(event.id, event) // flip the heart back; never an error state here
      setBar((b) => barAfter(b, { type: 'left', id: event.id }))
    }
  }

  async function unlike(event) {
    touched(event)
    replaceEvent(event.id, { ...event, liked: false })
    setBar((b) => barAfter(b, { type: 'left', id: event.id }))
    try {
      await toggleInterest(event) // liked -> sends the withdrawing skip
      onDecision?.()
    } catch {
      replaceEvent(event.id, event)
    }
  }

  async function going(event, burstFrom = null) {
    touched(event)
    try {
      replaceEvent(event.id, await mustGo(event)) // RSVP going + like: it lands on My list
      setBar((b) => barAfter(b, { type: 'going', id: event.id }))
      if (burstFrom) celebrate(burstFrom, 'going')
      onDecision?.()
    } catch {
      /* the offer stays; pressing again retries */
    }
  }

  async function dislike(event) {
    touched(event)
    setBar((b) => barAfter(b, { type: 'left', id: event.id }))
    try {
      replaceEvent(event.id, await notForMe(event))
      onDecision?.()
    } catch {
      /* keep the card as it was */
    }
  }

  async function undo(event) {
    try {
      replaceEvent(event.id, await undoNotForMe(event))
      onDecision?.()
    } catch {
      /* the overlay stays; pressing again retries */
    }
  }

  function expand(event) {
    touched(event)
    if (expandedId !== event.id) recordSignal({ event_id: event.id, kind: 'detail', surface: 'deck' })
    setExpandedId(toggleExpanded(expandedId, event.id))
  }

  // The whole deck works from the keyboard: arrows decide and move, Enter toggles details.
  useEffect(() => {
    function onKey(e) {
      const event = deck[active]
      if (!event) return
      if (e.key === 'ArrowRight') like(event)
      else if (e.key === 'ArrowLeft') dislike(event)
      else if (e.key === 'ArrowDown') advance(active)
      else if (e.key === 'ArrowUp') advance(active - 2)
      else if (e.key === 'Enter') expand(event)
      else if (e.key === 'Escape') setExpandedId(null)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deck, active, expandedId])

  if (deck.length === 0) return empty ? empty({ allDecided }) : null

  return (
    <div className="deck" ref={deckRef} onScroll={onScroll}>
      {deck.map((event, i) => (
        <div className="deck-slide" key={event.id}>
          <DeckCard
            event={event}
            position={i}
            expanded={expandedId === event.id}
            bar={bar?.id === event.id ? bar : null}
            acted={acted}
            chip={chip?.(event)}
            onLike={like}
            onUnlike={unlike}
            onGoing={going}
            onDislike={dislike}
            onUndo={undo}
            onExpand={expand}
            onCollapse={() => setExpandedId(null)}
            onDone={() => advance(i)}
            onNext={() => advance(i)}
          />
        </div>
      ))}
      {/* The end of the deck: everything here has been seen. */}
      <div className="deck-slide" aria-hidden="true">
        <div className="deck-card deck-end">
          {end ?? (
            <>
              <BirdIcon size={44} />
              <p className="muted">You're all caught up.</p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export default function Discover() {
  const { events, error, replaceEvent, setList } = useEventList('feed', () => api.getFeed().then((page) => page.events))
  const acted = useRef(new Set()) // event ids touched this visit (the Deck adds to it; the retune reads it)
  // Multi-day events read poorly as a single swipe (they have their own page), and
  // decided cards belong to My list (the Deck hides them), so the deck is the rest in
  // the backend's ranked order.
  const deckEvents = useMemo(() => (events ?? []).filter((e) => !isMultiDay(e)), [events])
  const [tuned, setTuned] = useState(false) // the "✦ Tuned for you" cue, briefly

  // What the retune reads when its timer fires (state captured at schedule time is stale).
  const eventsRef = useRef(events)
  eventsRef.current = events
  const activeRef = useRef(0)
  const retuneTimer = useRef(null)
  const latest = useRef(createLatest())

  // After a decision, ask the server for its new opinion and let it rearrange only the
  // cards the user has not reached or touched (retune.js). The cue shows only when
  // something actually moved, so the recommender is seen working, never claimed to.
  function scheduleRetune() {
    clearTimeout(retuneTimer.current)
    retuneTimer.current = setTimeout(async () => {
      const stamp = latest.current.begin()
      let page
      try {
        page = await api.getFeed()
      } catch {
        return // signals and actions already landed; the next visit re-ranks anyway
      }
      if (!latest.current.isCurrent(stamp)) return // a newer retune superseded this one
      const list = eventsRef.current ?? []
      const deckNow = list.filter((e) => !isMultiDay(e))
      const activeId = deckNow[activeRef.current]?.id ?? null
      const { order, changed } = retuneTail(list, page.events, activeId, acted.current, isMultiDay)
      if (!changed) return
      setList(order)
      setTuned(true)
    }, RETUNE_DELAY_MS)
  }

  useEffect(() => () => clearTimeout(retuneTimer.current), [])

  useEffect(() => {
    if (!tuned) return undefined
    const t = setTimeout(() => setTuned(false), TUNED_CUE_MS)
    return () => clearTimeout(t)
  }, [tuned])

  return (
    <div className="deck-page">
      {/* The page title exists for the transition and screen readers; the deck is the page. */}
      <h1 className="sr-only" style={{ viewTransitionName: 'page-title-discover', viewTransitionClass: 'page-title' }}>
        Discover
      </h1>
      {error && <p className="error fade-in deck-note">Could not load events: {error}</p>}
      {!events && !error && <p className="muted loading deck-note">Loading…</p>}
      {/* The order ahead just changed to follow the user's decisions. Brief, factual. */}
      {tuned && <div className="deck-tuned" role="status">✦ Tuned for you</div>}
      {events && (
        <Deck
          events={deckEvents}
          replaceEvent={replaceEvent}
          acted={acted.current}
          hideDecidedCards
          onDecision={scheduleRetune}
          onActiveIndex={(i) => { activeRef.current = i }}
          empty={({ allDecided }) => (
            <div className="deck-empty fade-in">
              <BirdIcon size={44} />
              {allDecided ? (
                <p className="muted">
                  You've decided on everything here. <Link to="/catalog" viewTransition>Browse the Catalog \u2192</Link>
                </p>
              ) : (
                <p className="muted">Nothing upcoming. Check back later.</p>
              )}
            </div>
          )}
        />
      )}
    </div>
  )
}

// How far a horizontal drag must go to count as a decision.
const COMMIT_PX = 80

// The corner chip once the event is on the user's list.
const STATUS_CHIP = {
  going: { label: "I'm Going!", Icon: CheckIcon },
  interested: { label: "Maybe I'll Go", Icon: StarIcon },
}

function DeckCard({
  event, position, expanded, bar, acted, chip = null,
  onLike, onUnlike, onGoing, onDislike, onUndo, onExpand, onCollapse, onDone, onNext,
}) {
  const ref = useRef(null)
  const heartRef = useRef(null)
  const goRef = useRef(null)
  const [drag, setDrag] = useState(null) // {startX, startY, dx, horizontal} while the pointer is down
  const [leaving, setLeaving] = useState(null) // 'right' | 'left' while flying off
  const [photo, setPhoto] = useState('none') // 'none' | 'loaded' | 'broken'
  const [why, setWhy] = useState(false) // the "Why this is recommended" sheet
  const sheetDrag = useRef(null) // {startY, atTop} while a pointer is down on a sheet
  const moved = useRef(false) // the pointer travelled: that press was a drag, not a tap
  const titleRef = useRef(null)

  // A long title steps its font down until the whole of it fits a third of the card,
  // rather than being cut off; refitted when the card changes size.
  useLayoutEffect(() => {
    const title = titleRef.current
    const card = ref.current
    if (!title || !card) return undefined
    function fit() {
      const budget = Math.max(96, card.clientHeight * 0.32)
      const size = fitTitleSize(TITLE_SIZES, (px) => {
        title.style.fontSize = `${px}px`
        return title.scrollHeight <= budget
      })
      title.style.fontSize = `${size}px`
    }
    fit()
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(fit) : null
    observer?.observe(card)
    return () => observer?.disconnect()
  }, [event.title])

  // One sheet at a time: opening the details (button, Enter, a tap on the title) closes the why.
  useEffect(() => {
    if (expanded) setWhy(false)
  }, [expanded])

  // Escape closes the why sheet, as it closes the details.
  useEffect(() => {
    if (!why) return undefined
    const onKey = (e) => e.key === 'Escape' && setWhy(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [why])

  function toggleWhy() {
    if (!why && expanded) onCollapse()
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
    commit(dx > 0 ? 'right' : 'left')
  }

  function commit(side) {
    if (reduceMotion()) {
      decide(side)
      return
    }
    setLeaving(side)
    setTimeout(() => {
      setLeaving(null)
      decide(side)
    }, 240)
  }

  function decide(side) {
    if (side === 'right') onLike(event, heartRef.current)
    else onDislike(event)
    onDone()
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
      if (e.target.closest('.deck-details, .deck-actions, .deck-side, .deck-top, .deck-rsvp-bar, a, button')) return
      onCollapse()
      return
    }
    if (e.target.closest('.deck-body') && !e.target.closest('a, button')) onExpand(event)
  }

  const place = eventPlace(event)
  const organizer = event.organizer ?? prettySourceId(event.source_id)
  const tags = (event.tags ?? []).slice(0, 4)
  const status = STATUS_CHIP[event.rsvp_status]
  const when = deckWhen(event)
  const lines = whyLines(event)
  const groups = whyGroups(lines)
  const headline = whyHeadline(event)
  const hasPhoto = photo === 'loaded'
  const style = {
    // The generative art is the fallback and the loading state; the photo (below)
    // covers it once it actually arrives, so there is never an empty card.
    background: aurora(event),
    ...(drag?.horizontal && drag.dx
      ? { transform: `translateX(${drag.dx}px) rotate(${drag.dx / 24}deg)`, transition: 'none' }
      : undefined),
  }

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
      {/* The poster at its own aspect ratio over a blurred copy of itself: nothing is
          stretched, and the title block below never sits on text baked into the image. */}
      {event.image_url && photo !== 'broken' && (
        <>
          <img className="deck-photo-backdrop" src={event.image_url} alt="" aria-hidden="true" draggable="false" />
          <span className="deck-photo-frame">
            <img
              className="deck-photo"
              src={event.image_url}
              alt=""
              loading="lazy"
              draggable="false"
              onLoad={() => setPhoto('loaded')}
              onError={() => setPhoto('broken')}
            />
          </span>
        </>
      )}
      {/* The scrim keeps the title readable over a photo; over art it just deepens the base. */}
      <span className="deck-scrim" aria-hidden="true" />
      {!hasPhoto && (
        <span className="deck-mark" aria-hidden="true">
          <SourceBadge event={event} size={48} />
          <span className="deck-monogram">{initials(event.title)}</span>
        </span>
      )}

      <header className="deck-top">
        <span className="deck-chips">
          <span className="deck-when">
            <span className="deck-cal" aria-hidden="true"><b>{when.tile.month}</b>{when.tile.day}</span>
            {when.line}
          </span>
          {event.category && <span className="deck-kind">{event.category}</span>}
          {status && (
            <span className={`deck-status deck-status-${event.rsvp_status}`}>
              <status.Icon size={13} />
              {status.label}
            </span>
          )}
          {chip}
        </span>
        {event.source_url && (
          <a
            className="deck-action deck-action-small"
            href={event.source_url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label="Open the event page"
            onClick={(e) => {
              e.stopPropagation()
              acted.add(event.id)
              recordSignal({ event_id: event.id, kind: 'link', surface: 'deck', position })
            }}
          >
            <ExternalLinkIcon />
          </a>
        )}
      </header>

      <div className="deck-body">
        <h2 className="deck-title" ref={titleRef}>{event.title}</h2>
        <p className="deck-where">
          {organizer}
          {place && <> · {place.name}</>}
        </p>
        {tags.length > 0 && (
          <ul className="deck-tags" aria-label="Tags">
            {tags.map((tag) => (
              <li key={tag} className="tag">{prettyTag(tag)}</li>
            ))}
          </ul>
        )}
        {/* Why it is here, as a footnote under everything else: a minor detail, not a
            headline. A tap lists every reason. */}
        {headline && lines.length > 0 && (
          <button
            type="button"
            className={`deck-why-trigger${why ? ' on' : ''}`}
            aria-expanded={why}
            aria-label={`Why this is recommended: ${headline}`}
            onClick={(e) => {
              e.stopPropagation()
              toggleWhy()
            }}
          >
            <SparkleIcon size={11} />
            <span className="deck-why-text">{headline}</span>
            <ChevronRightIcon size={11} />
          </button>
        )}
      </div>

      {/* After a heart: the one worded moment, "save it as going?". Auto-dismisses. */}
      {bar && (
        <div className="deck-rsvp-bar fade-in" role="group" aria-label="Save to My list">
          {bar.phase === 'offer' ? (
            <>
              <button type="button" ref={goRef} className="btn btn-small must-go" onClick={() => onGoing(event, goRef.current)}>
                <CheckIcon size={13} />
                I'll Go!
              </button>
              <Link className="deck-bar-link" to="/mine" viewTransition>My list →</Link>
            </>
          ) : (
            <>
              <span className="deck-bar-saved">
                <CheckIcon size={13} />
                On your list
              </span>
              <Link className="deck-bar-link" to="/mine" viewTransition>My list →</Link>
            </>
          )}
        </div>
      )}

      {/* The two decisions in the middle, icons only; details and the next card in the
          corners, smaller. All above the sheets, so the info button can always close what
          it opened. */}
      <button
        type="button"
        className={`deck-action deck-action-small deck-side deck-side-left${expanded ? ' on' : ''}`}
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
        className="deck-action deck-action-small deck-side deck-side-right"
        aria-label="Next event"
        title="Next event"
        onClick={onNext}
      >
        <ArrowDownIcon size={19} />
      </button>
      <div className="deck-actions">
        <button type="button" className="deck-action deck-action-no" aria-label="Not for me" onClick={() => commit('left')}>
          <CloseIcon size={22} />
        </button>
        <button
          type="button"
          ref={heartRef}
          className={`deck-action deck-action-yes${event.liked ? ' on' : ''}`}
          aria-label="I'm interested"
          aria-pressed={Boolean(event.liked)}
          onClick={() => (event.liked ? onUnlike(event) : onLike(event, heartRef.current))}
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
          {/* The full panel (calendar buttons, every tag) lives on the Catalog page. */}
          <p className="deck-detail-more">
            <Link to={`/catalog?event=${event.id}`} viewTransition>More →</Link>
          </p>
        </div>
      )}

      {/* Why this is recommended: a small box just above the footnote, one line per term
          of the card's score, strongest pull first, then what holds it back. The x
          closes it, as do a tap outside, the footnote again, and Escape. */}
      {why && lines.length > 0 && (
        <div
          className="deck-why"
          role="dialog"
          aria-label="Why this is recommended"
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
                setWhy(false)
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
          <CloseIcon size={34} />
          <button type="button" className="deck-action" aria-label="Undo Not for me" onClick={() => onUndo(event)}>
            <UndoIcon size={22} />
          </button>
        </div>
      )}
    </article>
  )
}


/** One term of the score on one line: + or - (a sparkle for the variety pass), its words,
 *  and one to three dots for how much it weighs against the card's strongest term. */
function WhyRow({ line, max }) {
  const held = line.weight !== null && line.weight < 0
  const dots = whyDots(line.weight, max)
  return (
    <li className={`deck-why-item${held ? ' held' : ''}`}>
      <span className="deck-why-sign" aria-hidden="true">{line.weight === null ? '\u2726' : held ? '\u2212' : '+'}</span>
      <span className="deck-why-label">
        {line.label}
        {dots > 0 && <span className="sr-only"> ({held ? 'against' : ['', 'light', 'medium', 'strong'][dots]})</span>}
      </span>
      {dots > 0 ? (
        <span className="deck-why-dots" aria-hidden="true">
          {[1, 2, 3].map((d) => <i key={d} className={d <= dots ? 'on' : ''} />)}
        </span>
      ) : <span />}
    </li>
  )
}
