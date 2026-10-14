// The event detail panel (DESIGN.md "Event detail"). Slides in from the right over
// whichever list page is showing; full screen on phones. Which event is open lives in
// the URL as ?event=<id>, so the link is shareable and Back closes it.
//
// The page owns the list of events. It hands the open one in as `event`, gets
// `onChange(next)` when a decision changes it (null means "remove it"), and `onClose()`
// when the panel should go away.
import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Thumbnail from './Thumbnail.jsx'
import { mustGo, mightGo, notForMe } from '../decisions.js'
import { calendarUrl, formatLongDate, formatTimeRange, mapsUrl, monthDay, prettySourceId } from '../format.js'

/** Reads ?event=<id> and finds it in `events`. Pages call this and render <EventPanel>. */
export function useOpenEvent(events) {
  const [params, setParams] = useSearchParams()
  const isOpen = params.has('event')
  const id = Number(params.get('event'))
  const event = (isOpen && events?.find((e) => e.id === id)) || null

  const close = useCallback(() => {
    // replace: true so closing does not add a history entry that Back would reopen.
    setParams(
      (next) => {
        next.delete('event')
        return next
      },
      { replace: true },
    )
  }, [setParams])

  return { isOpen, event, close }
}

export default function EventPanel({ event, onChange, onClose }) {
  const [busy, setBusy] = useState(null) // which decision is in flight
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(false)

  // Escape closes; the page behind stops scrolling while the panel is open.
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = previous
    }
  }, [onClose])

  async function decide(key, fn) {
    setBusy(key)
    setError(null)
    try {
      const next = await fn(event)
      onChange(next)
      if (next === null) onClose() // "Not for me": the event is gone, nothing to show
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(null)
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
      <div className="panel-backdrop" onClick={onClose} />
      <aside className="panel" role="dialog" aria-modal="true" aria-labelledby="panel-title">
        <div className="panel-bar">
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            ‹ Back
          </button>
          <span className="spacer" />
          {event && (
            <button type="button" className="btn btn-small" onClick={copyLink}>
              {copied ? 'Copied' : 'Copy link'}
            </button>
          )}
          {event?.source_url && (
            <a className="btn btn-small" href={event.source_url} target="_blank" rel="noopener noreferrer">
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
  const interested = event.rsvp_status === 'interested'
  const organizer = event.organizer ?? prettySourceId(event.source_id)
  const { month, day } = monthDay(event.start_time)
  const place = [event.location_name, event.location_address].filter(Boolean).join(', ')

  return shell(
    <>
      <Thumbnail event={event} size={240} />
      <h2 id="panel-title">{event.title}</h2>
      <p className="panel-organizer">{organizer}</p>

      <div className="fact">
        <div className="fact-icon">
          <span>{month}</span>
          <strong>{day}</strong>
        </div>
        <div>
          <div className="fact-main">{formatLongDate(event.start_time)}</div>
          <div className="fact-sub">{formatTimeRange(event.start_time, event.end_time)}</div>
        </div>
      </div>

      {event.location_name && (
        <div className="fact">
          <div className="fact-icon">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11z" />
              <circle cx="12" cy="10" r="2.5" />
            </svg>
          </div>
          <div>
            <div className="fact-main">{event.location_name}</div>
            {event.location_address && (
              <a className="fact-sub" href={mapsUrl(place)} target="_blank" rel="noopener noreferrer">
                {event.location_address}
              </a>
            )}
          </div>
        </div>
      )}

      {event.tags?.length > 0 && (
        <div className="tags">
          {event.tags.map((tag) => (
            <span key={tag} className="tag">#{tag}</span>
          ))}
        </div>
      )}

      <div className="decision-box">
        <h3>Your call</h3>
        <div className="decision-buttons">
          <button
            type="button"
            className={`btn ${going ? 'btn-primary' : ''}`}
            disabled={going || busy !== null}
            onClick={() => decide('going', mustGo)}
          >
            {going ? 'Going ✓' : busy === 'going' ? 'Saving…' : event.rsvp_url ? 'Must go! RSVP ↗' : 'Must go!'}
          </button>
          <button
            type="button"
            className={`btn ${interested ? 'btn-outline' : ''}`}
            disabled={interested || busy !== null}
            onClick={() => decide('interested', mightGo)}
          >
            {interested ? 'Saved ✓' : busy === 'interested' ? 'Saving…' : 'Might go'}
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            disabled={busy !== null}
            onClick={() => decide('hide', notForMe)}
          >
            {busy === 'hide' ? 'Hiding…' : 'Not for me'}
          </button>
        </div>
        <p className="decision-note">
          {event.rsvp_url ? 'RSVP required. Must go opens the sign-up page in a new tab.' : 'Walk-ins welcome. No sign-up needed.'}
        </p>
        {error && <p className="form-error">{error}</p>}
      </div>

      {event.why_for_you && (
        <section className="section">
          <h3>Why you should come</h3>
          <p>{event.why_for_you}</p>
        </section>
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

      <a className="btn" href={calendarUrl(event)} target="_blank" rel="noopener noreferrer">
        Add to Google Calendar
      </a>
    </>,
  )
}
