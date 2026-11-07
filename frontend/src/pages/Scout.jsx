// "AI Recommendations" (code name Scout, like the backend): a few picks for today, chosen
// by the model from the user's profile and the upcoming events, each with a one-sentence
// reason (POST /me/picks; app/scout.py). The backend makes one set per user per day, so
// opening the page again costs nothing, and a bigger count asks for a fresh set. The
// page is /recommendations; "Scout" never reaches the user, "the AI" does.
//
// Three things can stand in for the picks: an empty profile (422) sends the user to the
// questionnaire; no model behind the gateway (503), or a model that failed (502, final:
// the gateway already retried), shows the top of the user's feed instead, said plainly
// as the feed's top and not Scout's, with the failure in a quiet line for whoever is
// debugging; any other failure is an error.
// The tiles are the usual EventTile, so the heart, I'm Going and the panel (?event=<id>)
// all work here.
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../api.js'
import EventTile from '../components/EventTile.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import { SparkleIcon } from '../components/icons.jsx'
import { withViewTransition } from '../motion.js'

const COUNTS = [3, 5, 10]

export default function Scout() {
  const [count, setCount] = useState(5)
  // { status: 'loading' | 'picks' | 'fallback' | 'profile' | 'error', ... }
  const [state, setState] = useState({ status: 'loading' })
  const requestId = useRef(0) // a count changed mid-call: the older answer is dropped
  const shown = useRef(false) // something has been on the page: later changes animate

  useEffect(() => {
    const id = ++requestId.current
    // The first set simply appears (the CSS fade-in covers that); a change of count
    // cross-fades from the old set, so the tiles glide rather than jump.
    const settle = (next) => {
      if (id !== requestId.current) return
      if (shown.current) withViewTransition(() => setState(next))
      else setState(next)
      shown.current = true
    }
    setState({ status: 'loading' })
    api.scoutPicks({ count }).then(
      (result) => settle({ status: 'picks', result }),
      async (err) => {
        if (err.status === 422) return settle({ status: 'profile', message: err.message })
        if (err.status !== 503 && err.status !== 502) return settle({ status: 'error', message: err.message })
        try {
          const { events } = await api.getFeed()
          settle({ status: 'fallback', events: events.slice(0, count), failed: err.status === 502 ? err.message : null })
        } catch (inner) {
          settle({ status: 'error', message: inner.message })
        }
      },
    )
  }, [count])

  const events = state.status === 'picks' ? state.result.picks.map((p) => p.event)
    : state.status === 'fallback' ? state.events
    : null
  const panel = useOpenEvent(events)

  // A decision on a tile or in the panel: the card is replaced in whichever list holds it.
  function replaceEvent(id, next) {
    setState((s) => {
      if (s.status === 'picks') {
        const picks = next ? s.result.picks.map((p) => (p.event.id === id ? { ...p, event: next } : p))
          : s.result.picks.filter((p) => p.event.id !== id)
        return { ...s, result: { ...s.result, picks } }
      }
      if (s.status === 'fallback') {
        return { ...s, events: next ? s.events.map((e) => (e.id === id ? next : e)) : s.events.filter((e) => e.id !== id) }
      }
      return s
    })
  }

  const tile = (event, i) => (
    <EventTile event={event} active={panel.event?.id === event.id} onChange={(next) => replaceEvent(event.id, next)} surface="catalog" position={i} />
  )

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so a new set never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-scout', viewTransitionClass: 'page-title' }}>
          <h1>AI Recommendations</h1>
          <p className="subtitle">A few picks for today, chosen by the AI from your profile and what is coming up.</p>
        </div>
        <div className="mode-switch scout-count" role="radiogroup" aria-label="How many picks">
          {COUNTS.map((n) => (
            <button key={n} type="button" role="radio" aria-checked={count === n} className={count === n ? 'on' : ''} onClick={() => setCount(n)}>
              {n}
            </button>
          ))}
        </div>
      </div>

      {state.status === 'loading' && <p className="loading muted">Reading the upcoming events…</p>}
      {state.status === 'error' && <p className="error fade-in">Could not get picks: {state.message}</p>}

      {state.status === 'profile' && (
        <div className="card scout-note fade-in">
          <p>The AI needs your profile first: it picks from what you wrote and chose there.</p>
          <p className="muted">
            <Link to="/welcome">Answer the questionnaire</Link> or <Link to="/profile">fill in your profile</Link>, then come back.
          </p>
        </div>
      )}

      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {state.status === 'picks' && <PicksNote result={state.result} />}
          {state.status === 'fallback' && (
            <div className="card scout-note fade-in">
              <p>
                {state.failed ? 'The AI could not pick right now' : 'The AI that picks for you is not connected right now'}, so these
                are the top {state.events.length} of your feed instead.
              </p>
              {state.failed && <p className="muted scout-failed">{state.failed}</p>}
            </div>
          )}
          {state.status === 'picks' && state.result.picks.length > 0 && (
            <div className="event-list">
              <div className="grid">
                {state.result.picks.map((pick, i) => (
                  <div key={pick.event.id} className="scout-pick">
                    {tile(pick.event, i)}
                    <p className="scout-reason">
                      <SparkleIcon size={13} />
                      <span>{pick.reason}</span>
                    </p>
                  </div>
                ))}
              </div>
            </div>
          )}
          {state.status === 'fallback' && state.events.length > 0 && (
            <div className="event-list">
              <div className="grid">{state.events.map((event, i) => <div key={event.id}>{tile(event, i)}</div>)}</div>
            </div>
          )}
        </div>

        {panel.isOpen && events && (
          <EventPanel event={panel.event} onClose={panel.close} onChange={(next) => replaceEvent(panel.event.id, next)} />
        )}
      </div>
    </>
  )
}

/** When the set was made and from how much; what it means when it is short or empty. */
function PicksNote({ result }) {
  const made = new Date(result.generated_at)
  const today = made.toDateString() === new Date().toDateString()
  const when = `${today ? 'today' : made.toLocaleDateString()} at ${made.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}`
  const n = result.picks.length
  if (n === 0) {
    return (
      <div className="card scout-note fade-in">
        <p>The AI read {result.candidates} upcoming events {when} and found nothing that fits your profile.</p>
        <p className="muted">
          A wider <Link to="/profile">profile</Link> gives it more to go on.
        </p>
      </div>
    )
  }
  return (
    <p className="muted small scout-made fade-in">
      Picked {when} from {result.candidates} upcoming events.
      {n < result.requested && ` Only ${n} fit well enough.`}
    </p>
  )
}
