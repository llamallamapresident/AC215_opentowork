// One event in a chat answer, in three sizes:
//   hero     the only pick: art beside the text on wide screens, above it on phones
//   card     two to six picks: a row each, one under the other: a date tile in the
//            category's colors, the words, and I'll go with the heart at the row's end
//            (under the words on phones). The whole row opens the details.
//   compact  a row in a More row: a small date tile, the title, when, and where
// No icons stand in for words: when and where are one plain line, and the category and
// where the pick came from are one small line over the title.
// Each shows where the pick came from, in words fit for the answer's plan (chat.viaChip:
// "Coming up" when the student asked to leave their taste out, "Popular" on a popularity
// search), its category (with the one an answer's category filter matched, when that is
// not its own: chat.cardCategories), the assistant's sentence about it (chat.pickWhy),
// and the user's state (Going, Maybe, Not for me); an event already under way says so
// in place of its start (format.underWay). I'll go is the app's one style for it
// (styles.css .btn-go), as on Catalog's tiles and the event panel. The big ones offer I'll go and the
// heart; every size opens the event's details (EventPanel) through `onOpen`.
//
// Decisions go through decisions.js, which publishes them on the event bus; the page
// applies them to every card showing the event (chat.applyToEntries). The heart flips at
// once through `onLocal` and back if the call fails. Chat cards send no implicit signals
// (spec D11).
import { useId, useState } from 'react'
import EventArt from '../EventArt.jsx'
import FriendsGoing from '../FriendsGoing.jsx'
import { CheckIcon, ChevronRightIcon, ExternalLinkIcon, HeartIcon } from '../icons.jsx'
import { artCategory } from '../../art.js'
import { celebrate } from '../../celebrate.js'
import { mustGo, toggleInterest, undoMustGo, undoNotForMe } from '../../decisions.js'
import { DECISION_LABELS, categoryLabel, decisionState, eventPlace, monthDay, underWay, whenShort } from '../../format.js'
import { cardCategories, pickWhy, viaChip } from '../../chat.js'

const L = DECISION_LABELS
const SAVE_FAILED = "Couldn't save that. Try again."

// The code-written whys a More row's own title already says.
const SAID_BY_THE_ROW = new Set(['Matches your question', 'Matches your words'])

/** The decision buttons' shared logic: busy while a call is out, a friendly error after. */
function useDecide(event, onLocal) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  // `start` makes the call: invoked at once, inside the click, so mustGo can open the
  // sign-up page before anything awaits. `from` bursts confetti once it is saved.
  async function decide(start, from = null, kind = 'going') {
    setBusy(true)
    setError(null)
    try {
      const pending = start()
      await pending
      if (from) celebrate(from, kind)
    } catch {
      setError(SAVE_FAILED)
    } finally {
      setBusy(false)
    }
  }

  async function heart(e) {
    const from = e.currentTarget
    const before = event
    setError(null)
    onLocal?.({ ...event, liked: !event.liked })
    try {
      const next = await toggleInterest(before)
      if (next.liked) celebrate(from, 'interested')
    } catch {
      onLocal?.(before)
      setError(SAVE_FAILED)
    }
  }

  return { busy, error, decide, heart }
}

/** The small mark once the user decided: Going, Maybe, Not for me (the heart shows
 *  itself on its button). On the hero's art, or in a row's line over the title. */
function StatePill({ event, className = 'chat-card-state' }) {
  const state = decisionState(event)
  if (!state || state === 'liked') return null
  return (
    <span className={`state-pill state-pill-${state} ${className}`}>
      {state === 'going' && <CheckIcon size={11} />}
      {L[state].state}
    </span>
  )
}

/** The day as a calendar tile, "DEC / 19", in the event's category colors: what a row
 *  shows where a big card showed its art. Decorative: the line under the title says it. */
function DateTile({ event, className = '' }) {
  const { month, day } = monthDay(event.start_time)
  const cat = artCategory(event)
  return (
    <span
      className={`chat-date ${className}`}
      style={{ '--date-c': `var(--cat-${cat})`, '--date-bg': `var(--cat-${cat}-bg)` }}
      aria-hidden="true"
    >
      <span className="chat-date-month">{month}</span>
      <span className="chat-date-day">{day}</span>
    </span>
  )
}

export default function ChatCard({ pick, plan = null, codeWhy = false, variant = 'card', onOpen, onLocal, rowWhy = false }) {
  const { event, via } = pick
  const why = pickWhy(pick, plan, { codeWritten: codeWhy })
  const chip = viaChip(pick, plan)
  const categories = cardCategories(event, plan)
  const titleId = useId()
  const { busy, error, decide, heart } = useDecide(event, onLocal)
  const going = event.rsvp_status === 'going'
  const liked = Boolean(event.liked)
  const dismissed = Boolean(event.dismissed)
  const place = eventPlace(event)
  // An event already under way says so ("Started 25 min ago · until 8:30 PM"), rather
  // than "Today · 5:30 PM" as if it were still to come.
  const live = underWay(event)
  const when = live ?? whenShort(event)
  const open = () => onOpen(event.id)

  if (variant === 'compact') {
    const shownWhy = rowWhy && why && !SAID_BY_THE_ROW.has(why) ? why : ''
    return (
      <li className={`chat-mini${dismissed ? ' chat-mini-dismissed' : ''}`}>
        <DateTile event={event} className="chat-mini-art" />
        <div className="chat-mini-body">
          <button type="button" className="chat-mini-title" onClick={open}>
            {event.title}
          </button>
          {/* When, then where on a line of its own: side by side, the place (the Maps
              link people scan for) shrank to "Onl…" on a phone. */}
          <p className={`chat-mini-meta${live ? ' chat-live' : ''}`}>{when}</p>
          {place && (
            <p className="chat-mini-place">
              <span>{place.name}</span>
            </p>
          )}
          {shownWhy && <p className="chat-mini-why">{shownWhy}</p>}
        </div>
        <div className="chat-mini-side">
          <StatePill event={event} />
          <button
            type="button"
            className={`icon-btn chat-mini-heart${liked ? ' on' : ''}`}
            aria-pressed={liked}
            aria-label={`${L.liked.action}: ${event.title}`}
            title={L.liked.action}
            disabled={dismissed}
            onClick={heart}
          >
            <HeartIcon filled={liked} />
          </button>
          <button type="button" className="icon-btn chat-mini-open" aria-label={`Details: ${event.title}`} title="Details" onClick={open}>
            <ChevronRightIcon size={16} />
          </button>
        </div>
        {error && (
          <p className="chat-card-error chat-mini-error" role="alert">
            {error}
          </p>
        )}
      </li>
    )
  }

  const hero = variant === 'hero'
  const eyebrow = (categories.length > 0 || chip || !hero) && (
    <p className="chat-card-eyebrow">
      {categories.length > 0 && (
        <span className="chat-card-cat" style={{ color: `var(--cat-${categories[0]}, var(--muted))` }}>
          {categories.map(categoryLabel).join(' · ')}
        </span>
      )}
      {chip && (
        <span className={`chat-via chat-via-${via}`} title={chip.hint}>
          {chip.label}
        </span>
      )}
      {/* Maybe has no button of its own on a row: I'll go says Going, Undo says hidden. */}
      {!hero && decisionState(event) === 'interested' && <StatePill event={event} className="chat-card-state-inline" />}
    </p>
  )
  const decisions = dismissed ? (
    <>
      <span className="chat-card-hidden">Hidden from your feed</span>
      <button type="button" className="btn btn-small" disabled={busy} onClick={() => decide(() => undoNotForMe(event))}>
        Undo
      </button>
    </>
  ) : (
    <>
      <button
        type="button"
        className={`btn btn-go chat-go${going ? ' on' : ''}`}
        aria-pressed={going}
        title={going ? 'Press again to undo' : event.rsvp_url ? 'Also opens the sign-up page' : undefined}
        disabled={busy}
        onClick={(e) => (going ? decide(() => undoMustGo(event)) : decide(() => mustGo(event), e.currentTarget, 'going'))}
      >
        {going ? <CheckIcon size={13} /> : null}
        {going ? L.going.state : L.going.action}
        {!going && event.rsvp_url && <ExternalLinkIcon size={12} />}
      </button>
      <button
        type="button"
        className={`btn chat-heart${liked ? ' on' : ''}${hero ? '' : ' chat-heart-icon'}`}
        aria-pressed={liked}
        aria-label={L.liked.action}
        title={L.liked.action}
        onClick={heart}
      >
        <HeartIcon filled={liked} size={15} />
        {hero && <span className="chat-heart-label">{L.liked.action}</span>}
      </button>
    </>
  )

  return (
    <article className={`chat-card chat-card-${variant}${dismissed ? ' chat-card-dismissed' : ''}`} aria-labelledby={titleId}>
      {hero ? (
        <EventArt key={event.id} event={event} className="chat-card-art">
          <StatePill event={event} />
        </EventArt>
      ) : (
        <DateTile event={event} className="chat-card-date" />
      )}
      <div className="chat-card-body">
        {eyebrow}
        <h3 className="chat-card-title" id={titleId}>
          {/* On a row the title's button covers the whole card (::after), so a tap
              anywhere but the buttons opens the details. */}
          <button type="button" className="chat-card-open" onClick={open}>
            {event.title}
          </button>
        </h3>
        <p className="chat-card-line">
          <span className={live ? 'chat-live' : undefined}>{when}</span>
          {place && <span className="chat-card-place">{` · ${place.name}`}</span>}
        </p>
        <FriendsGoing event={event} compact={!hero} className="chat-card-friends" />
        {why && <p className="chat-card-why">{why}</p>}
        {hero && (
          <div className="chat-card-actions">
            {decisions}
            <button type="button" className="btn btn-ghost chat-details" onClick={open} aria-label={`Details: ${event.title}`}>
              Details
              <ChevronRightIcon size={14} />
            </button>
          </div>
        )}
        {error && (
          <p className="chat-card-error" role="alert">
            {error}
          </p>
        )}
      </div>
      {!hero && <div className="chat-card-actions">{decisions}</div>}
    </article>
  )
}
