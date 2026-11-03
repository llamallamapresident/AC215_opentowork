// Flit: the one-card-at-a-time deck. The ranked feed as full-screen cards that snap
// vertically like Reels; a swipe right (or the heart) is a like, a swipe left (or the
// cross) is Not for me, and simply moving on is itself a signal: the card's dwell time
// goes to /signals, with a `pass` when the user looked for a second or more and left
// without touching anything (signals.js). Actions are icon-only by design.
//
// The deck shares the 'feed' list with Discover (useEventList), so likes and dislikes
// made here are already reflected there. A disliked card stays in the deck under an
// undo overlay until the user leaves, like Discover's "Not for me · Undo".
import { useEffect, useMemo, useRef, useState } from 'react'
import api from '../api.js'
import { useEventList } from '../useEventList.js'
import { notForMe, toggleInterest, undoNotForMe } from '../decisions.js'
import { celebrate } from '../celebrate.js'
import { eventPlace, formatWhen, initials, isMultiDay, prettySourceId, prettyTag } from '../format.js'
import { BirdIcon, ChevronIcon, CloseIcon, ExternalLinkIcon, HeartIcon, UndoIcon } from '../components/icons.jsx'
import { recordSignal, useCardSignals } from '../signals.js'

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

export default function Flit() {
  const { events, error, replaceEvent } = useEventList('feed', () => api.getFeed().then((page) => page.events))
  // Multi-day events read poorly as a single swipe (they have their own page), so the
  // deck is the feed's single-date cards in the backend's ranked order.
  const deck = useMemo(() => (events ?? []).filter((e) => !isMultiDay(e)), [events])

  const deckRef = useRef(null)
  const [active, setActive] = useState(0)
  const [expandedId, setExpandedId] = useState(null)
  const acted = useRef(new Set()) // event ids touched this visit: no pass for these

  function onScroll() {
    const el = deckRef.current
    if (el) setActive(Math.max(0, Math.round(el.scrollTop / el.clientHeight)))
  }

  function advance(from) {
    const next = deckRef.current?.children[from + 1]
    next?.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth' })
  }

  function touched(event) {
    acted.current.add(event.id)
  }

  async function like(event, burstFrom = null) {
    touched(event)
    if (event.liked) return // a second right-swipe has nothing to add
    replaceEvent(event.id, { ...event, liked: true })
    try {
      await api.recordInteraction(event.id, 'like')
      if (burstFrom) celebrate(burstFrom, 'going')
    } catch {
      replaceEvent(event.id, event) // flip the heart back; never an error state here
    }
  }

  async function unlike(event) {
    touched(event)
    replaceEvent(event.id, { ...event, liked: false })
    try {
      await toggleInterest(event) // liked -> sends the withdrawing skip
    } catch {
      replaceEvent(event.id, event)
    }
  }

  async function dislike(event) {
    touched(event)
    try {
      replaceEvent(event.id, await notForMe(event))
    } catch {
      /* keep the card as it was */
    }
  }

  async function undo(event) {
    try {
      replaceEvent(event.id, await undoNotForMe(event))
    } catch {
      /* the overlay stays; pressing again retries */
    }
  }

  function expand(event) {
    touched(event)
    const opening = expandedId !== event.id
    if (opening) recordSignal({ event_id: event.id, kind: 'detail', surface: 'flit' })
    setExpandedId(opening ? event.id : null)
  }

  // The whole deck works from the keyboard: arrows decide and move, Enter opens.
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

  return (
    <div className="flit-page">
      {/* The page title exists for the transition and screen readers; the deck is the page. */}
      <h1 className="sr-only" style={{ viewTransitionName: 'page-title-flit', viewTransitionClass: 'page-title' }}>
        Flit
      </h1>
      {error && <p className="error fade-in flit-note">Could not load events: {error}</p>}
      {!events && !error && <p className="muted loading flit-note">Loading…</p>}
      {events && deck.length === 0 && (
        <div className="flit-empty fade-in">
          <BirdIcon size={44} />
          <p className="muted">Nothing upcoming. Check back later.</p>
        </div>
      )}
      {deck.length > 0 && (
        <div className="flit-deck" ref={deckRef} onScroll={onScroll}>
          {deck.map((event, i) => (
            <div className="flit-slide" key={event.id}>
              <FlitCard
                event={event}
                position={i}
                expanded={expandedId === event.id}
                acted={acted.current}
                onLike={like}
                onUnlike={unlike}
                onDislike={dislike}
                onUndo={undo}
                onExpand={expand}
                onDone={() => advance(i)}
              />
            </div>
          ))}
          {/* The end of the deck: everything upcoming has been seen. */}
          <div className="flit-slide" aria-hidden="true">
            <div className="flit-card flit-other flit-end">
              <BirdIcon size={44} />
              <p className="muted">You're all caught up.</p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

// How far a horizontal drag must go to count as a decision.
const COMMIT_PX = 80

function FlitCard({ event, position, expanded, acted, onLike, onUnlike, onDislike, onUndo, onExpand, onDone }) {
  const ref = useRef(null)
  const heartRef = useRef(null)
  const [drag, setDrag] = useState(null) // {startX, startY, dx, horizontal} while the pointer is down
  const [leaving, setLeaving] = useState(null) // 'right' | 'left' while flying off

  // Impression and dwell for this card; a look of a second or more with no action at
  // all becomes a pass. Not when the tab was hidden (that exit is the clock stopping,
  // not the user moving on) and not for a card already decided or opened.
  useCardSignals(ref, {
    eventId: event.id,
    surface: 'flit',
    position,
    onExit: (ms) => {
      if (ms >= 1000 && !acted.has(event.id) && !document.hidden && !event.dismissed) {
        recordSignal({ event_id: event.id, kind: 'pass', surface: 'flit', position })
      }
    },
  })

  // Hand-rolled swipe: horizontal drags are ours (the deck keeps vertical scrolling via
  // touch-action: pan-y). A drag past COMMIT_PX flies the card off and decides.
  function onPointerDown(e) {
    if (event.dismissed || leaving || e.button > 0) return
    setDrag({ startX: e.clientX, startY: e.clientY, dx: 0, horizontal: false })
  }

  function onPointerMove(e) {
    if (!drag) return
    const dx = e.clientX - drag.startX
    const dy = e.clientY - drag.startY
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

  const place = eventPlace(event)
  const organizer = event.organizer ?? prettySourceId(event.source_id)
  const tags = (event.tags ?? []).slice(0, 4)
  const style = drag?.horizontal && drag.dx
    ? { transform: `translateX(${drag.dx}px) rotate(${drag.dx / 24}deg)`, transition: 'none' }
    : undefined

  return (
    <article
      ref={ref}
      className={[
        'flit-card',
        `flit-${event.category ?? 'other'}`,
        leaving ? `flit-leave-${leaving}` : '',
        event.dismissed ? 'flit-card-dismissed' : '',
      ].filter(Boolean).join(' ')}
      style={style}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={() => setDrag(null)}
      aria-label={event.title}
    >
      <span className="flit-watermark" aria-hidden="true">{initials(event.title)}</span>

      <header className="flit-top">
        <span className="flit-when">{formatWhen(event)}</span>
        {event.source_url && (
          <a
            className="flit-action flit-action-small"
            href={event.source_url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label="Open the event page"
            onClick={(e) => {
              e.stopPropagation()
              acted.add(event.id)
              recordSignal({ event_id: event.id, kind: 'link', surface: 'flit', position })
            }}
          >
            <ExternalLinkIcon />
          </a>
        )}
      </header>

      <div className="flit-body">
        <h2 className="flit-title">{event.title}</h2>
        <p className="flit-where">
          {organizer}
          {place && <> · {place.name}</>}
        </p>
        {tags.length > 0 && (
          <ul className="flit-tags" aria-label="Tags">
            {tags.map((tag) => (
              <li key={tag} className="tag">{prettyTag(tag)}</li>
            ))}
          </ul>
        )}
      </div>

      {/* The three decisions, icons only. */}
      <div className="flit-actions">
        <button type="button" className="flit-action flit-action-no" aria-label="Not for me" onClick={() => commit('left')}>
          <CloseIcon size={22} />
        </button>
        <button
          type="button"
          className={`flit-action flit-action-open${expanded ? ' on' : ''}`}
          aria-label={expanded ? 'Close details' : 'Show details'}
          aria-expanded={expanded}
          onClick={() => onExpand(event)}
        >
          <ChevronIcon size={22} />
        </button>
        <button
          type="button"
          ref={heartRef}
          className={`flit-action flit-action-yes${event.liked ? ' on' : ''}`}
          aria-label="I'm interested"
          aria-pressed={Boolean(event.liked)}
          onClick={() => (event.liked ? onUnlike(event) : onLike(event, heartRef.current))}
        >
          <HeartIcon filled={Boolean(event.liked)} size={22} />
        </button>
      </div>

      {expanded && (
        <div className="flit-details" onPointerDown={(e) => e.stopPropagation()}>
          {place && (
            <p className="flit-detail-fact">
              {place.href ? (
                <a
                  href={place.href}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => recordSignal({ event_id: event.id, kind: 'link', surface: 'flit', position })}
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
        </div>
      )}

      {event.dismissed && (
        <div className="flit-undo-overlay">
          <CloseIcon size={34} />
          <button type="button" className="flit-action" aria-label="Undo Not for me" onClick={() => onUndo(event)}>
            <UndoIcon size={22} />
          </button>
        </div>
      )}
    </article>
  )
}
