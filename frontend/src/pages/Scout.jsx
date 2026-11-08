// "AI Recommendations" (code name Scout, like the backend): today's picks as the Discover
// deck, one full-screen card at a time, so the page feels like the app's signature
// surface rather than a list. Every card wears a "Personalized for you" marker, and its
// why footnote is the model's one sentence on why it fits (POST /me/picks; app/scout.py,
// picks.js). The backend makes one set per user per day, so reopening the page costs
// nothing. Five a day, on purpose: the end slide says tomorrow brings five more.
//
// What stands in for the picks: an empty profile (422) is a card that sends the user to
// the questionnaire; no model behind the gateway (503), or a model that failed (502,
// final: the gateway already retried), shows the top of the user's feed as the same deck
// under a banner, each card marked "Top of your feed"; anything else is an error. The
// page is /recommendations; "Scout" never reaches the user, "the AI" does.
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../api.js'
import { Deck } from './Discover.jsx'
import { BirdIcon, SparkleIcon } from '../components/icons.jsx'
import { isMultiDay } from '../format.js'
import { cardsFromPicks } from '../picks.js'

const COUNT = 5 // the day's five

export default function Scout() {
  // { status: 'loading' | 'picks' | 'fallback' | 'profile' | 'error', cards?, ... }
  const [state, setState] = useState({ status: 'loading' })
  const requestId = useRef(0) // the page unmounted and remounted mid-call: the older answer is dropped

  useEffect(() => {
    const id = ++requestId.current
    const settle = (next) => {
      if (id === requestId.current) setState(next)
    }
    api.scoutPicks({ count: COUNT }).then(
      (result) => settle({
        status: 'picks', cards: cardsFromPicks(result.picks), candidates: result.candidates, generatedAt: result.generated_at,
      }),
      async (err) => {
        if (err.status === 422) return settle({ status: 'profile' })
        if (err.status !== 503 && err.status !== 502) return settle({ status: 'error', message: err.message })
        try {
          const { events } = await api.getFeed()
          settle({
            status: 'fallback',
            cards: events.filter((e) => !isMultiDay(e)).slice(0, COUNT),
            failed: err.status === 502 ? err.message : null,
          })
        } catch (inner) {
          settle({ status: 'error', message: inner.message })
        }
      },
    )
  }, [])

  // A decision on a card: the card is replaced in place (its marker and why come along,
  // since the decisions spread the card).
  function replaceEvent(id, next) {
    setState((s) => {
      if (!s.cards) return s
      return { ...s, cards: next ? s.cards.map((c) => (c.id === id ? next : c)) : s.cards.filter((c) => c.id !== id) }
    })
  }

  const picks = state.status === 'picks'
  const chip = picks
    ? () => (
        <span className="deck-kind deck-ai">
          <SparkleIcon size={12} />
          Personalized for you
        </span>
      )
    : () => <span className="deck-kind deck-ai deck-ai-plain">Top of your feed</span>

  return (
    <div className="deck-page">
      {/* The page title exists for the transition and screen readers; the deck is the page. */}
      <h1 className="sr-only" style={{ viewTransitionName: 'page-title-scout', viewTransitionClass: 'page-title' }}>
        AI Recommendations
      </h1>
      {state.status === 'loading' && <p className="muted loading deck-note">The AI is reading the upcoming events…</p>}
      {state.status === 'error' && <p className="error fade-in deck-note">Could not get picks: {state.message}</p>}

      {state.status === 'profile' && (
        <div className="deck-empty fade-in">
          <SparkleIcon size={44} />
          <p className="muted">The AI needs your profile first: it picks from what you wrote and chose there.</p>
          <p className="muted">
            <Link to="/welcome">Answer the questionnaire</Link> or <Link to="/profile">fill in your profile</Link>.
          </p>
        </div>
      )}

      {/* Why these are not the AI's picks. The failure itself is a hover away, for debugging. */}
      {state.status === 'fallback' && (
        <div className="deck-banner" role="status" title={state.failed ?? undefined}>
          {state.failed ? 'The AI could not pick right now' : 'The AI is not connected right now'}: the top of your feed instead
        </div>
      )}

      {state.cards && (
        <Deck
          events={state.cards}
          replaceEvent={replaceEvent}
          chip={chip}
          end={
            <>
              <SparkleIcon size={44} />
              <p className="muted">{picks ? "That's today's five. Tomorrow brings five more." : "That's the top of your feed for now."}</p>
              <Link className="btn btn-small deck-end-link" to="/catalog" viewTransition>Browse the Catalog →</Link>
            </>
          }
          empty={() => (
            <div className="deck-empty fade-in">
              <BirdIcon size={44} />
              <p className="muted">
                {picks
                  ? `The AI read ${state.candidates} upcoming events and found nothing that fits your profile.`
                  : 'Nothing upcoming. Check back later.'}
              </p>
              {picks && (
                <p className="muted">
                  A wider <Link to="/profile">profile</Link> gives it more to go on.
                </p>
              )}
            </div>
          )}
        />
      )}
    </div>
  )
}
