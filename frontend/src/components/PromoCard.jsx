// One of the day's picks, as the daily pop-up shows it (components/DailyPicks.jsx): big
// art with the chip ("✦ Picked for you today", or "Popular this week" when the picks are
// the model-free fallback or the user is new), where the pager goes, then the facts
// people decide on (what, when and how soon, where, who is going) and the assistant's
// sentence about why. Details (the button, or a tap on the title) opens in place: the
// description, the organizer, the place on a map, the event page, and "Open in Catalog".
//
// The art is the event's own (components/EventArt.jsx), never a blank band: without a
// photo, its date as a poster in its category's colors, with the source at its foot,
// shows at once; a photo, when there is one, fades in over it once it has loaded, whole
// over a blurred copy of itself, as on every surface, since many listings are text
// posters whose own title a crop would cut. DailyPicks preloads the photos while the
// picks load (preloadArt), so the first one is usually there already.
//
// Three answers, each moving on to the next pick: I'll go (the RSVP, and the sign-up
// page when there is one), ♥ Interested, and Not for me, which says "Hidden · Undo" for
// five seconds first. They go through decisions.js, so the deck behind, Catalog and Chat
// all see them (eventBus.js), and the card shows the state the bus brings back. No
// implicit signals from here (spec D11).
import { useEffect, useId, useRef, useState } from 'react'
import EventArt from './EventArt.jsx'
import FriendsGoing from './FriendsGoing.jsx'
import { CheckIcon, ChevronIcon, ExternalLinkIcon, HeartIcon, NotForMeIcon, PeopleIcon, PinIcon, SparkleIcon } from './icons.jsx'
import { celebrate } from '../celebrate.js'
import { mustGo, notForMe, toggleInterest, undoMustGo, undoNotForMe } from '../decisions.js'
import { DECISION_LABELS, categoryLabel, eventPlace, sourceLabel, timeUntil, whenShort } from '../format.js'
import { UNDO_MS, detailsText, goingText, soonText } from '../picks.js'

const L = DECISION_LABELS
// How long a saved answer stays on screen (the confetti, the "Going" state) before the
// next pick slides in.
const GOING_PAUSE_MS = 900
const HEART_PAUSE_MS = 700

export default function PromoCard({ pick, chip, titleId, titleRef, pager, foot = null, onAdvance, onOpenInCatalog }) {
  const { event, why } = pick
  const [details, setDetails] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [undoing, setUndoing] = useState(false) // the five seconds of "Hidden · Undo"
  const timer = useRef(null)
  const detailsId = useId()

  useEffect(() => () => clearTimeout(timer.current), [])
  const later = (fn, ms) => {
    clearTimeout(timer.current)
    timer.current = setTimeout(fn, ms)
  }

  const going = event.rsvp_status === 'going'
  const liked = Boolean(event.liked)
  const dismissed = Boolean(event.dismissed)
  const place = eventPlace(event)
  const when = whenShort(event)
  const soon = soonText(when, timeUntil(event))
  const proof = (event.friends_going ?? []).length > 0 ? null : goingText(event)
  const description = detailsText(event.description)

  // `start` runs inside the click (mustGo opens the sign-up page before any await);
  // `then` gets what the decision returned once it is saved.
  async function decide(start, then) {
    setBusy(true)
    setError(null)
    try {
      const next = await start()
      then?.(next)
    } catch {
      setError("Couldn't save that. Try again.")
    } finally {
      setBusy(false)
    }
  }

  function go(e) {
    const from = e.currentTarget
    if (going) return decide(() => undoMustGo(event))
    return decide(
      () => mustGo(event),
      () => {
        celebrate(from, 'going')
        later(onAdvance, GOING_PAUSE_MS)
      },
    )
  }

  function heart(e) {
    const from = e.currentTarget
    return decide(
      () => toggleInterest(event),
      (next) => {
        if (!next.liked) return
        celebrate(from, 'interested')
        later(onAdvance, HEART_PAUSE_MS)
      },
    )
  }

  function hide() {
    return decide(
      () => notForMe(event),
      () => {
        setUndoing(true)
        later(() => {
          setUndoing(false)
          onAdvance()
        }, UNDO_MS)
      },
    )
  }

  function undo() {
    clearTimeout(timer.current)
    setUndoing(false)
    return decide(() => undoNotForMe(event))
  }

  return (
    <div className={`promo-card${details ? ' promo-card-open' : ''}`}>
      <EventArt key={event.id} event={event} eager className="promo-art">
        <span className={`promo-chip${chip.sparkle ? ' promo-chip-ai' : ''}`}>
          {chip.sparkle && <SparkleIcon size={12} />}
          {chip.text}
        </span>
      </EventArt>
      {pager}

      <div className="promo-body">
        <p className="promo-meta">
          {event.category && <span className={`badge badge-${event.category}`}>{categoryLabel(event.category)}</span>}
          <span>{when}</span>
          {soon && <span className="promo-soon">{soon}</span>}
        </p>
        {/* Where the dialog starts reading (initialFocusRef). A tap opens Details; the
            Details button below is the same for the keyboard. Up to three lines, so the
            answers stay where they were from pick to pick; Details shows all of it. */}
        <h2 id={titleId} ref={titleRef} tabIndex={-1} className="promo-title" onClick={() => setDetails((d) => !d)}>
          {event.title}
        </h2>
        {place && (
          <p className="promo-fact">
            <PinIcon size={15} />
            <span>{place.name}</span>
          </p>
        )}
        {(event.friends_going ?? []).length > 0 ? (
          <p className="promo-fact">
            <FriendsGoing event={event} />
          </p>
        ) : (
          proof && (
            <p className="promo-fact">
              <PeopleIcon size={15} />
              <span>{proof}</span>
            </p>
          )
        )}
        {why && <p className="promo-why">{why}</p>}

        <button
          type="button"
          className="promo-details-toggle"
          aria-expanded={details}
          aria-controls={detailsId}
          onClick={() => setDetails((d) => !d)}
        >
          {details ? 'Hide details' : 'Details'}
          <ChevronIcon size={14} />
        </button>
        <div id={detailsId} className="promo-details" hidden={!details}>
          {description ? <p className="promo-desc">{description}</p> : <p className="promo-desc promo-desc-none">The organizer hasn't posted a description.</p>}
          <dl className="promo-facts">
            <div>
              <dt>Organizer</dt>
              <dd>{sourceLabel(event.source_id) || 'Unknown'}</dd>
            </div>
            {place && (
              <div>
                <dt>Place</dt>
                <dd>
                  {place.href ? (
                    <a href={place.href} target="_blank" rel="noopener noreferrer">
                      {place.name} ↗
                    </a>
                  ) : (
                    place.name
                  )}
                  {place.address && <span className="promo-address">{place.address}</span>}
                </dd>
              </div>
            )}
          </dl>
          <div className="promo-links">
            {event.source_url && (
              <a className="btn btn-small" href={event.source_url} target="_blank" rel="noopener noreferrer">
                Event page
                <ExternalLinkIcon size={13} />
              </a>
            )}
            <button type="button" className="btn btn-small" onClick={() => onOpenInCatalog(event.id)}>
              Open in Catalog
            </button>
          </div>
        </div>
      </div>

      {/* The answers and the way to Chat stay together at the bottom of the card, also
          while open Details scroll under them, so nothing jumps when Details opens. */}
      <div className="promo-dock">
        <div className="promo-actions">
          {dismissed ? (
            <div className={`promo-undo${undoing ? ' promo-undo-timed' : ''}`} role="status" style={{ '--undo-ms': `${UNDO_MS}ms` }}>
              <span>Hidden · We'll show fewer like it</span>
              <button type="button" className="btn btn-small" disabled={busy} onClick={undo}>
                Undo
              </button>
            </div>
          ) : (
            <>
              {/* The app's one I'll go style, as the lead: solid while undecided (the one
                  primary action here), tinted once Going. */}
              <button
                type="button"
                className={`btn btn-go btn-go-lead promo-go${going ? ' on' : ''}`}
                aria-pressed={going}
                disabled={busy}
                title={going ? 'Press again to undo' : event.rsvp_url ? 'Also opens the sign-up page' : undefined}
                onClick={go}
              >
                {going && <CheckIcon size={14} />}
                {going ? L.going.state : L.going.action}
                {!going && event.rsvp_url && <ExternalLinkIcon size={13} />}
              </button>
              <button type="button" className={`btn promo-heart${liked ? ' on' : ''}`} aria-pressed={liked} disabled={busy} onClick={heart}>
                <HeartIcon filled={liked} size={15} />
                {L.liked.action}
              </button>
              <button type="button" className="btn btn-ghost promo-hide" disabled={busy} onClick={hide}>
                <NotForMeIcon size={15} />
                {L.dismissed.action}
              </button>
            </>
          )}
          {error && (
            <p className="promo-error" role="alert">
              {error}
            </p>
          )}
        </div>
        {foot}
      </div>
    </div>
  )
}
