// One row in Catalog's list, laid out left to right: thumbnail (with a corner icon when
// the user has said they are going, a check, or Maybe, a star), then the date line (the
// time alone under a day header, tileWhen; the date range of a multi-day event; "Started
// 25 min ago · until 8 PM" once it is under way, format.js underWay) with its match
// badge (Top pick, Good match: only once the recommender has tiers for the user,
// `showMatch`), title, organizer and place (the place alone when it names the organizer;
// on phones each on its own line, so the place is never cut to "Harvard A…"), then one
// line of the friends going, the category, Multi-day and as many of its tags as fit
// (Recurring first for a series of sessions, format.js isRecurring). The decisions sit at
// the row's right end (under it on phones), in the words of format.js DECISION_LABELS:
// Maybe (when set, a button that takes it back), the ♥ Interested heart and I'll go
// (styles.css .btn-go, the one look of I'll go everywhere).
//
// Each decision reports the event's new state through onChange: the updated card. The
// heart flips at once and back if the call fails, and a failure is worded as the
// panel words it (EventPanel decisionError), never as the backend's own text.
// decisions.js publishes every change, so the deck and Social see it too.
//
// Clicking anywhere on the tile opens the detail panel by adding ?event=<id> to the
// current URL, keeping its other parameters. The title is the real link and is stretched
// over the tile with CSS; the buttons are lifted above it so they do not also open the
// panel. Each tile carries a view-transition-name near the screen, so layout changes
// animate it (motion.js), and reports what was seen (signals.js) on `surface` at
// `position`, its place in the list as shown.
import { useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import Thumbnail from './Thumbnail.jsx'
import FriendsGoing from './FriendsGoing.jsx'
import { decisionError } from './EventPanel.jsx'
import {
  DECISION_LABELS,
  categoryLabel,
  eventPlace,
  eventSpan,
  formatDuration,
  formatWhen,
  isRecurring,
  prettySourceId,
  prettyTag,
  tagGroup,
  underWay,
} from '../format.js'
import { CheckIcon, HeartIcon, SparkleIcon, StarIcon } from './icons.jsx'
import { mustGo, toggleInterest, undoMightGo, undoMustGo, undoNotForMe } from '../decisions.js'
import { tileTransitionName, useNearViewport } from '../motion.js'
import { celebrate } from '../celebrate.js'
import { useCardSignals } from '../signals.js'
import { TIER_BADGES, TIER_TITLES, chipLabel } from '../filters.js'
import '../styles/catalog.css'

// Said by the date line or the badges already.
const SAID_ELSEWHERE = new Set(['multi-day', 'all-day'])
const L = DECISION_LABELS

// The icon on the thumbnail's corner for each rsvp_status.
const STATUS = {
  going: { label: L.going.state, Icon: CheckIcon },
  interested: { label: L.interested.state, Icon: StarIcon },
}

/** The thumbnail's corner icon. Keyed by status, so a change replays its pop-in. */
export function StatusIcon({ status }) {
  const shown = STATUS[status]
  if (!shown) return null
  return (
    <span key={status} className={`status-icon status-${status}`} role="img" aria-label={shown.label} title={shown.label}>
      <shown.Icon size={14} />
    </span>
  )
}

/** The chips on a tile: Recurring first for a series (`recurring`), then its
 *  subcategories and general tags by their taxonomy names (without the timing ones the
 *  date line says, nor Online when the place says it), else the extractor's tags. */
function tileTags(event, place, recurring) {
  const first = recurring ? [{ key: 'recurring', label: 'Recurring' }] : []
  const said = (slug) => tagGroup(slug) === 'timing' || (slug === 'virtual' && place?.online)
  const tagged = [...(event.subcategories ?? []), ...(event.general_tags ?? []).filter((slug) => !said(slug))]
  if (tagged.length > 0) return [...first, ...[...new Set(tagged)].map((slug) => ({ key: slug, label: chipLabel(slug) }))]
  const own = (event.tags ?? []).filter((tag) => !SAID_ELSEWHERE.has(tag) && !(recurring && tag === 'recurring'))
  return [...first, ...own.map((tag) => ({ key: tag, label: prettyTag(tag) }))]
}

/** The tile's date line. Under a day header (`grouped`, Catalog's Date sort) the header
 *  already names the day, so a one-day event says only its time ("4–5 PM", "All day");
 *  a multi-day event or a series keeps its whole line, which says more than the day. */
export function tileWhen(event, grouped = false, now = new Date()) {
  const full = formatWhen(event, now)
  const span = eventSpan(event)
  if (!grouped || span.multiDay || span.series) return full
  const cut = full.indexOf(' · ')
  return cut > 0 ? full.slice(cut + 3) : full
}

export default function EventTile({ event, onChange, active = false, surface = 'catalog', position, showMatch = false, grouped = false }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const location = useLocation()
  const ref = useRef(null)
  const near = useNearViewport(ref)
  // Implicit signals: which tiles were actually seen, and for how long (signals.js).
  useCardSignals(ref, { eventId: event.id, surface, position })

  const organizer = event.organizer ?? prettySourceId(event.source_id)
  const place = eventPlace(event)
  // "Harvard Art Museums · Harvard Art Museums" says it twice: the place alone then.
  const placeNamesOrganizer = Boolean(place && !place.online && organizer && place.name.toLowerCase().includes(organizer.toLowerCase()))
  const span = eventSpan(event)
  const live = span.multiDay ? null : underWay(event)
  const recurring = !span.multiDay && isRecurring(event)
  const tags = tileTags(event, place, recurring)
  const category = event.category ?? 'other'
  const tier = showMatch ? TIER_BADGES[event.match] : null
  const params = new URLSearchParams(location.search)
  params.set('event', event.id)

  // `from`: the button to burst confetti from once the decision is saved (celebrate.js).
  async function run(decision, from = null) {
    setBusy(true)
    setError(null)
    try {
      onChange(await decision(event)) // the page swaps in the updated event
      if (from) celebrate(from, 'going')
    } catch (err) {
      setError(decisionError(err))
    } finally {
      setBusy(false)
    }
  }

  async function interest() {
    setError(null)
    onChange({ ...event, liked: !event.liked })
    try {
      await toggleInterest(event)
    } catch (err) {
      onChange(event)
      setError(decisionError(err))
    }
  }

  const going = event.rsvp_status === 'going'

  return (
    <article
      ref={ref}
      className={`tile${active ? ' tile-active' : ''}${event.dismissed ? ' tile-dismissed' : ''}`}
      aria-current={active || undefined}
      // Named only near the screen (motion.js). viewTransitionClass lets styles.css style
      // every tile's transition at once.
      style={near ? { viewTransitionName: tileTransitionName(event.id), viewTransitionClass: 'tile' } : undefined}
    >
      <div className="tile-media">
        <Thumbnail event={event} size={64} />
        <StatusIcon status={event.rsvp_status} />
      </div>
      <div className="tile-body">
        <p className="tile-date">
          {live && live !== 'Ended' ? (
            <>
              <span className="live">{live}</span>
              {span.allDay && ' · All day'}
            </>
          ) : (
            tileWhen(event, grouped)
          )}
          {tier && (
            <span className={`cat-tier cat-tier-${event.match}`} title={TIER_TITLES[event.match]}>
              {event.match === 'top' && <SparkleIcon size={11} />}
              {tier}
            </span>
          )}
        </p>
        <h3 className="tile-title">
          <Link to={{ search: `?${params}` }} className="tile-link" viewTransition>
            {event.title}
          </Link>
        </h3>
        <p className="tile-where">
          {!placeNamesOrganizer && <span className="tile-org">{organizer}</span>}
          {place && !placeNamesOrganizer && (
            <span className="tile-sep" aria-hidden="true">
              {' · '}
            </span>
          )}
          {/* Lifted above the tile's link (styles.css), so it opens the map, not the panel. */}
          {place?.href ? (
            <a className="tile-place" href={place.href} target="_blank" rel="noopener noreferrer" title={place.online ? 'Open the event page' : 'Open in Google Maps'}>
              {place.name}
            </a>
          ) : (
            place && <span className="tile-place-text">{place.name}</span>
          )}
        </p>
        {/* One line: the friends going, then the category and the tags, as many as fit. */}
        <div className="tile-meta">
          <FriendsGoing event={event} compact className="cat-tile-friends" />
          <ul className="tile-tags" aria-label="Tags">
            <li className={`badge badge-${category} cat-badge-type`}>{categoryLabel(category)}</li>
            {span.multiDay && <li className="badge badge-multiday">Multi-day · {formatDuration(span.days)}</li>}
            {tags.map((tag) => (
              <li key={tag.key} className={`tag${tag.key === 'recurring' ? ' tag-recurring' : ''}`}>
                {tag.label}
              </li>
            ))}
          </ul>
        </div>
        {error && <p className="error small tile-error">{error}</p>}
      </div>
      <div className="tile-foot">
          {/* Marked Not for me: dimmed, and Undo instead of the actions, until the user
              leaves the page (useEventList.js). */}
          {event.dismissed ? (
            <span className="tile-actions tile-undo">
              <span className="small muted">Not for me · hidden when you leave</span>
              <button type="button" className="btn btn-small" onClick={() => run(undoNotForMe)} disabled={busy}>
                Undo
              </button>
            </span>
          ) : (
            // Fixed order, so nothing shifts when a status changes: the Maybe badge (when
            // set) appears to the left, the heart and I'll go keep their places.
            <span className="tile-actions">
              {/* Maybe is set from the panel; here it can be taken back, like Going. */}
              {event.rsvp_status === 'interested' && (
                <button
                  type="button"
                  className="status-label status-label-interested"
                  aria-pressed="true"
                  title={`${L.interested.state}. Click to take it back.`}
                  onClick={() => run(undoMightGo)}
                  disabled={busy}
                >
                  <StarIcon size={13} />
                  {L.interested.state}
                </button>
              )}
              <button
                type="button"
                className={`icon-btn heart${event.liked ? ' on' : ''}`}
                aria-pressed={Boolean(event.liked)}
                aria-label={L.liked.action}
                title={event.liked ? `${L.liked.state}. Click to take it back.` : `${L.liked.action}: show me more like this`}
                onClick={interest}
              >
                <HeartIcon filled={event.liked} />
              </button>
              {/* A toggle: I'll go, then again to undo it. Same width either way. */}
              <button
                type="button"
                className={`btn btn-small btn-go cat-go${going ? ' on' : ''}`}
                aria-pressed={going}
                title={going ? `${L.going.state}. Click again to take it back.` : `${L.going.action}: save it to your plans`}
                onClick={(e) => (going ? run(undoMustGo) : run(mustGo, e.currentTarget))}
                disabled={busy}
              >
                {going && <CheckIcon size={13} />}
                {going ? L.going.state : L.going.action}
              </button>
            </span>
          )}
      </div>
    </article>
  )
}
