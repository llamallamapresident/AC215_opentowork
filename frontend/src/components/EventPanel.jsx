// The event detail panel (DESIGN.md "Event detail"). On wide screens it slides in as a
// column to the right of the list, which stays visible and scrollable beside it; the page
// lays the two out with .split (styles.css). On phones there is no room for both, so it
// slides in over the list, full screen. Which event is open lives in the URL as
// ?event=<id>, so the link is shareable and Back closes it.
//
// The page owns the list of events. It hands the open one in as `event`, gets
// `onChange(next)` when a decision changes it (null means "remove it"), and `onClose()`
// when the panel should go away.
import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Thumbnail from './Thumbnail.jsx'
import PlaceMap, { hasCoordinates } from './PlaceMap.jsx'
import { celebrate } from '../celebrate.js'
import { AppleIcon, GoogleCalendarIcon, HeartIcon, OutlookIcon, ThumbDownIcon } from './icons.jsx'
import { mustGo, mightGo, notForMe, toggleInterest, undoMightGo, undoMustGo, undoNotForMe } from '../decisions.js'
import { recordSignal } from '../signals.js'
import {
  eventPlace,
  eventSpan,
  formatDuration,
  formatWhenLong,
  googleCalendarUrl,
  hostOf,
  icsDataUrl,
  icsFileName,
  monthDay,
  outlookCalendarUrl,
  prettySourceId,
  prettyTag,
} from '../format.js'

// Below this width the panel covers the list instead of sitting beside it. Keep in step
// with the @media rules for .split in styles.css.
const NARROW = '(max-width: 899px)'

/** Reads ?event=<id> and finds it in `events`. Pages call this and render <EventPanel>. */
export function useOpenEvent(events) {
  const [params, setParams] = useSearchParams()
  const isOpen = params.has('event')
  const id = Number(params.get('event'))
  const event = (isOpen && events?.find((e) => e.id === id)) || null

  const close = useCallback(() => {
    // replace: true so closing does not add a history entry that Back would reopen.
    // viewTransition: the panel slides out and the list glides back to full width.
    setParams(
      (next) => {
        next.delete('event')
        return next
      },
      { replace: true, viewTransition: true },
    )
  }, [setParams])

  return { isOpen, event, close }
}

/** "alice_demo going", "alice_demo and bob_demo going", "alice_demo and 4 others going". */
function friendsGoingText(friends) {
  const names = friends.map((f) => f.username)
  if (names.length === 1) return `${names[0]} going`
  if (names.length === 2) return `${names[0]} and ${names[1]} going`
  if (names.length === 3) return `${names[0]}, ${names[1]} and ${names[2]} going`
  return `${names[0]}, ${names[1]} and ${names.length - 2} others going`
}

export default function EventPanel({ event, onChange, onClose }) {
  const [busy, setBusy] = useState(null) // which decision is in flight
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(false)

  // Implicit signals: opening the panel is a `detail`, following the event's own page
  // or its map is a `link` (signals.js). Once per event while the panel stays open.
  useEffect(() => {
    if (event) recordSignal({ event_id: event.id, kind: 'detail', surface: 'panel' })
  }, [event?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  const linkSignal = () => event && recordSignal({ event_id: event.id, kind: 'link', surface: 'panel' })

  // Escape closes. On phones the panel covers the list, so the page behind stops
  // scrolling; on wide screens the list stays usable beside it.
  const narrow = window.matchMedia?.(NARROW).matches ?? false
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    const previous = document.body.style.overflow
    if (narrow) document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = previous
    }
  }, [onClose, narrow])

  // `from`: the button to burst confetti from once it is saved, as `kind` (celebrate.js).
  async function decide(key, fn, from = null) {
    setBusy(key)
    setError(null)
    try {
      const next = await fn(event)
      onChange(next)
      if (from) celebrate(from, key)
      if (next === null) onClose() // removed from the list: nothing left to show
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(null)
    }
  }

  // Flips at once, and back if the call fails, like the tile's heart.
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

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(window.location.href)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard blocked; the URL bar still has the link */
    }
  }

  const shell = (children) => (
    <>
      {/* Only shown on phones (styles.css); on wide screens the list stays clickable. */}
      <div className="panel-backdrop" onClick={onClose} />
      <aside
        className="panel"
        role="dialog"
        aria-modal={narrow}
        aria-labelledby="panel-title"
        style={{ viewTransitionName: 'event-panel' }}
      >
        <div className="panel-bar">
          <button type="button" className="btn btn-ghost" onClick={onClose} aria-label="Close event details">
            {narrow ? '‹ Back' : '✕ Close'}
          </button>
          <span className="spacer" />
          {event && (
            <button type="button" className="btn btn-small" onClick={copyLink}>
              {copied ? 'Copied' : 'Copy link'}
            </button>
          )}
          {event?.source_url && (
            <a className="btn btn-small" href={event.source_url} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
              Event page ↗
            </a>
          )}
        </div>
        {children}
      </aside>
    </>
  )

  if (!event) {
    return shell(
      <div className="placeholder">
        <p id="panel-title">That event is not in this list.</p>
      </div>,
    )
  }

  const going = event.rsvp_status === 'going'
  const dismissed = Boolean(event.dismissed) // Not for me, until the user leaves the page
  const interested = event.rsvp_status === 'interested'
  const organizer = event.organizer ?? prettySourceId(event.source_id)
  const { month, day } = monthDay(event.start_time)
  const place = eventPlace(event)
  const tags = (event.tags ?? []).filter((tag) => tag !== 'multi-day') // said by the label above the title
  const span = eventSpan(event)
  const when = formatWhenLong(event)
  let signUp = 'The organizer does not say whether sign-up is needed. Check the event page.'
  if (event.rsvp_url) signUp = "RSVP required. I'll Go! opens the sign-up page in a new tab."
  else if (tags.includes('registration-required')) signUp = 'Registration required. See the event page to sign up.'
  else if (tags.includes('walk-in')) signUp = 'Walk-ins welcome. No sign-up needed.'

  // Keyed by event, so switching events while the panel is open replays the fade-in.
  return shell(
    <div className="panel-content" key={event.id}>
      <Thumbnail event={event} banner />
      {span.multiDay && (
        <p className="panel-label">
          <span className="badge badge-multiday">Multi-day event · {formatDuration(span.days)}</span>
        </p>
      )}
      <h2 id="panel-title">{event.title}</h2>
      <p className="panel-organizer">{organizer}</p>

      <div className="fact">
        <div className="fact-icon">
          <span>{month}</span>
          <strong>{day}</strong>
        </div>
        <div>
          <div className="fact-main">{when.main}</div>
          <div className="fact-sub">{when.sub}</div>
        </div>
      </div>

      {place && (
        <div className="fact">
          <div className="fact-icon">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11z" />
              <circle cx="12" cy="10" r="2.5" />
            </svg>
          </div>
          {/* The place is a link: a venue to Google Maps, an online event to its page. */}
          <div>
            {place.href ? (
              <a className="fact-main" href={place.href} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
                {place.name} ↗
              </a>
            ) : (
              <div className="fact-main">{place.name}</div>
            )}
            {place.address && (
              <a className="fact-sub" href={place.href} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
                {place.address}
              </a>
            )}
            {place.online && place.href && <span className="fact-sub">Join details on the event page</span>}
            {!place.online && place.href && !place.address && <span className="fact-sub">Open in Google Maps</span>}
          </div>
        </div>
      )}
      {/* A small map, only when the extractor found the place's coordinates (geocode.py). */}
      {place && !place.online && hasCoordinates(event) && <PlaceMap events={[event]} className="place-map-panel" />}

      {/* The event's headcount. Hidden at zero: "0 going" reads as a warning, and a
          brand new event having nobody yet is not news. */}
      {event.going_count > 0 && (
        <div className="fact">
          <div className="fact-icon">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
              <circle cx="9" cy="7" r="4" />
              <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" />
            </svg>
          </div>
          <div>
            <div className="fact-main">
              {event.going_count} {event.going_count === 1 ? 'person' : 'people'} going
            </div>
            {/* Friends first: "2 friends going" is the line people act on, and the
                headcount above is the context for it. Names up to three, then a count,
                so a popular event does not turn into a wall of usernames. */}
            {event.friends_going?.length > 0 && (
              <span className="fact-sub">{friendsGoingText(event.friends_going)}</span>
            )}
            {event.rsvp_status === 'going' && <span className="fact-sub">including you</span>}
          </div>
        </div>
      )}

      {tags.length > 0 && (
        <div className="tags">
          {tags.map((tag) => (
            <span key={tag} className="tag">
              {prettyTag(tag)}
            </span>
          ))}
        </div>
      )}

      <div className="decision-box">
        <h3>Your call</h3>
        <div className="decision-buttons">
          <button
            type="button"
            className={`btn ${going ? 'btn-primary' : ''}`}
            aria-pressed={going}
            title={going ? 'Click again to undo' : undefined}
            disabled={busy !== null || dismissed}
            onClick={(e) => (going ? decide('going', undoMustGo) : decide('going', mustGo, e.currentTarget))}
          >
            {going ? "I'm Going! ✓" : busy === 'going' ? 'Saving…' : event.rsvp_url ? "I'll Go! RSVP ↗" : "I'll Go!"}
          </button>
          <button
            type="button"
            className={`btn ${interested ? 'btn-outline' : ''}`}
            aria-pressed={interested}
            title={interested ? 'Click again to undo' : undefined}
            disabled={busy !== null || dismissed}
            onClick={(e) => (interested ? decide('interested', undoMightGo) : decide('interested', mightGo, e.currentTarget))}
          >
            {interested ? "Maybe I'll Go ✓" : busy === 'interested' ? 'Saving…' : "Maybe I'll Go"}
          </button>
        </div>
        <p className="decision-note">{signUp}</p>
        {/* The two signals for the recommender, one under the other, each with a short
            note. Neither saves anything to My list. */}
        <div className="signal-rows">
          <button
            type="button"
            className={`btn interest-btn${event.liked ? ' on' : ''}`}
            aria-pressed={Boolean(event.liked)}
            disabled={dismissed}
            onClick={interest}
          >
            <HeartIcon filled={event.liked} />
            {event.liked ? 'Interested' : "I'm interested"}
          </button>
          <span className="decision-note">More like this in your feed.</span>
          {/* Not for me does not hide the event at once: it stays until the user leaves
              the page, and pressing it again undoes it. */}
          <button
            type="button"
            className={`btn not-for-me-btn${dismissed ? ' on' : ''}`}
            aria-pressed={dismissed}
            disabled={busy !== null}
            onClick={() => decide('hide', dismissed ? undoNotForMe : notForMe)}
          >
            <ThumbDownIcon />
            {dismissed ? 'Not for me ✓' : 'Not for me'}
          </button>
          <span className="decision-note">
            {dismissed ? 'Hidden once you leave this page. Press again to undo.' : 'Hide it and see fewer like it.'}
          </span>
        </div>
        {error && <p className="form-error">{error}</p>}
      </div>

      {event.why_for_you && (
        <section className="section">
          <h3>Why you should come</h3>
          <p>{event.why_for_you}</p>
        </section>
      )}

      {event.source_url && (
        <a className="source-link" href={event.source_url} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
          <span className="source-label">Original listing</span>
          <span>
            <strong>{prettySourceId(event.source_id)}</strong>
            <span className="source-host"> · {hostOf(event.source_url)} ↗</span>
          </span>
        </a>
      )}

      {event.description && (
        <section className="section">
          <h3>About</h3>
          <p>{event.description}</p>
        </section>
      )}

      {event.audience && (
        <section className="section">
          <h3>Who should come</h3>
          <p>{event.audience}</p>
        </section>
      )}

      <section className="section">
        <h3>Friends going</h3>
        <p className="hint">No friends on Yardbird yet.</p>
      </section>

      <section className="section">
        <h3>Add to calendar</h3>
        <div className="calendar-buttons">
          <a className="btn calendar-btn" href={googleCalendarUrl(event)} target="_blank" rel="noopener noreferrer">
            <GoogleCalendarIcon />
            Google
          </a>
          <a className="btn calendar-btn" href={outlookCalendarUrl(event)} target="_blank" rel="noopener noreferrer">
            <OutlookIcon />
            Outlook
          </a>
          {/* A file: Apple Calendar on iPhone and Mac opens it, as does any other calendar app. */}
          <a className="btn calendar-btn" href={icsDataUrl(event)} download={icsFileName(event)}>
            <AppleIcon />
            Apple / iOS (.ics)
          </a>
        </div>
      </section>
    </div>,
  )
}
