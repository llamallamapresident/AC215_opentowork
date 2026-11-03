// One row in Discover or My list: thumbnail left (with a corner icon when the event is on
// the user's list: a check for I'm Going, a star for Maybe I'll Go, named again in words beside
// the heart), then the date line (with its end, or the
// date range of a multi-day event), title, organizer and place, as many tags as fit on
// one line, and a footer with badges, the I'm interested heart, and one action button.
//
// Every tile has the heart and an I'm Going toggle (pressed again, it undoes); a Maybe I'll Go
// badge, when set, is a button that undoes it too; mode="mine"
// adds Remove. Each reports the event's new state through onChange: the updated card, or
// null to remove it.
// The heart is on every tile and flips at once; it flips back if the call fails.
//
// Clicking anywhere on the tile opens the detail panel by adding ?event=<id> to the
// current URL, keeping its other parameters (sort=date). The title is the real link and
// is stretched over the tile with CSS; the button is lifted above it so it does not also
// open the panel. Each tile carries a view-transition-name, so layout changes animate it
// (motion.js).
import { useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import Thumbnail from './Thumbnail.jsx'
import { eventPlace, eventSpan, formatDuration, formatWhen, prettySourceId, prettyTag } from '../format.js'
import { CheckIcon, HeartIcon, StarIcon } from './icons.jsx'
import { mustGo, removeFromList, toggleInterest, undoMightGo, undoMustGo, undoNotForMe } from '../decisions.js'
import { tileTransitionName, useNearViewport } from '../motion.js'
import { celebrate } from '../celebrate.js'
import { useCardSignals } from '../signals.js'

// Said by the date line or the badge already.
const TAGS_SHOWN_ELSEWHERE = new Set(['multi-day', 'all-day'])

// The icon on the thumbnail's corner for each rsvp_status.
const STATUS = {
  going: { label: "I'm Going!", Icon: CheckIcon },
  interested: { label: "Maybe I'll Go", Icon: StarIcon },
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

export default function EventTile({ event, onChange, mode = 'discover', active = false, surface = 'discover', position }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const location = useLocation()
  const ref = useRef(null)
  const near = useNearViewport(ref)
  // Implicit signals: which tiles were actually seen, and for how long (signals.js).
  useCardSignals(ref, { eventId: event.id, surface, position })

  const organizer = event.organizer ?? prettySourceId(event.source_id)
  const place = eventPlace(event)
  const span = eventSpan(event)
  const tags = (event.tags ?? []).filter((tag) => !TAGS_SHOWN_ELSEWHERE.has(tag))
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
      setError(err.message)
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
      setError(err.message)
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
        <Thumbnail event={event} />
        <StatusIcon status={event.rsvp_status} />
      </div>
      <div className="tile-body">
        <p className="tile-date">{formatWhen(event)}</p>
        <h3 className="tile-title">
          <Link to={{ search: `?${params}` }} className="tile-link" viewTransition>
            {event.title}
          </Link>
        </h3>
        <p className="tile-where">
          {organizer}
          {place && ' · '}
          {/* Lifted above the tile's link (styles.css), so it opens the map, not the panel. */}
          {place?.href ? (
            <a className="tile-place" href={place.href} target="_blank" rel="noopener noreferrer" title={place.online ? 'Open the event page' : 'Open in Google Maps'}>
              {place.name}
            </a>
          ) : (
            place?.name
          )}
        </p>
        {tags.length > 0 && (
          // One line; chips that do not fit are hidden by the overflow (styles.css .tile-tags).
          <ul className="tile-tags" aria-label="Tags">
            {tags.map((tag) => (
              <li key={tag} className="tag">
                {prettyTag(tag)}
              </li>
            ))}
          </ul>
        )}
        <div className="tile-foot">
          {span.multiDay && <span className="badge badge-multiday">Multi-day · {formatDuration(span.days)}</span>}
          {event.category && <span className={`badge badge-${event.category}`}>{event.category}</span>}
          {error && <span className="error small">{error}</span>}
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
            // Fixed order, so nothing shifts when a status changes: the Maybe I'll Go badge
            // (when set) appears to the left, the heart and I'm Going keep their places.
            <span className="tile-actions">
              {/* Maybe I'll Go is set from the panel; here it can be taken back, like I'm Going. */}
              {event.rsvp_status === 'interested' && (
                <button
                  type="button"
                  className="status-label status-label-interested"
                  aria-pressed="true"
                  title="Maybe I'll Go. Click to undo."
                  onClick={() => run(undoMightGo)}
                  disabled={busy}
                >
                  <StarIcon size={13} />
                  Maybe I'll Go
                </button>
              )}
              <button
                type="button"
                className={`icon-btn heart${event.liked ? ' on' : ''}`}
                aria-pressed={Boolean(event.liked)}
                aria-label="I'm interested"
                title={event.liked ? 'Interested. Click to take it back.' : "I'm interested: show me more like this"}
                onClick={interest}
              >
                <HeartIcon filled={event.liked} />
              </button>
              {/* A toggle: I'm Going, then again to undo it. Same width either way. */}
              <button
                type="button"
                className={`btn btn-small must-go${going ? ' on' : ''}`}
                aria-pressed={going}
                title={going ? "I'm Going! Click again to undo." : "I'll Go! Save it to My list as going"}
                onClick={(e) => (going ? run(undoMustGo) : run(mustGo, e.currentTarget))}
                disabled={busy}
              >
                {going && <CheckIcon size={13} />}
                {going ? "I'm Going!" : "I'll Go!"}
              </button>
              {mode === 'mine' && (
                <button type="button" className="btn btn-small btn-ghost" onClick={() => run(removeFromList)} disabled={busy}>
                  Remove
                </button>
              )}
            </span>
          )}
        </div>
      </div>
    </article>
  )
}
