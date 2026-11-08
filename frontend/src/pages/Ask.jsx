// Ask: a question in plain words, answered from the events in the feed. The backend's
// POST /ask finds the event chunks that fit (by embedding similarity, or Postgres
// full-text search when the question cannot be embedded; RAG_RETRIEVAL picks, see
// decision 0005) and has the model answer from those alone; the events the answer relied
// on come back as EventCards and show as the usual tiles, with the panel, so I'm Going
// and the heart work here too. The answer can hold line breaks (.ask-text is pre-line).
//
// When no model is behind the gateway (llm-service in stub mode, or unreachable) the
// backend answers 503. The page then does what the mock does: the upcoming events whose
// words match the question (filters.js wordMatches), said plainly as a word match, so
// the user gets something and never the gateway's own message.
//
// The page is /chat, not /ask: behind the Kubernetes Ingress the /ask prefix goes to the
// backend API (k8s/60-ingress.yaml), so a page at /ask would never reach the app on a reload.
import { useState } from 'react'
import api from '../api.js'
import EventList from '../components/EventList.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import { wordMatches } from '../filters.js'
import { withViewTransition } from '../motion.js'

const EXAMPLES = [
  'Any machine learning talks next week?',
  'Something social on Friday evening with free food',
  'Where can I learn about consulting careers?',
]

export default function Ask() {
  const [question, setQuestion] = useState('')
  // The last answered question, its answer, and the events the answer relied on; or,
  // with no model to answer, the question and the events whose words match it.
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const events = result?.events ?? null
  const panel = useOpenEvent(events)

  async function submit(text = question) {
    const asked = text.trim()
    if (!asked || busy) return
    setQuestion(asked)
    setBusy(true)
    setError(null)
    try {
      const { answer, events: found } = await api.ask(asked)
      withViewTransition(() => setResult({ question: asked, answer, events: found, matched: false }))
    } catch (err) {
      if (err.status !== 503) {
        setError(err.message)
      } else {
        // No model right now. A word match over the feed instead of an answer.
        try {
          const { events: feed } = await api.getFeed()
          const found = wordMatches(feed, asked)
          withViewTransition(() => setResult({ question: asked, answer: null, events: found, matched: true }))
        } catch (inner) {
          setError(inner.message)
        }
      }
    } finally {
      setBusy(false)
    }
  }

  function onKeyDown(event) {
    // Enter sends; Shift+Enter makes a new line, as in chat apps.
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  function replaceEvent(id, next) {
    setResult((r) => r && {
      ...r,
      events: next ? r.events.map((e) => (e.id === id ? next : e)) : r.events.filter((e) => e.id !== id),
    })
  }

  const count = result?.events.length ?? 0
  const basedOn = !result ? null
    : result.matched ? (count === 0 ? 'Nothing upcoming mentions those words.' : `${count} upcoming event${count === 1 ? '' : 's'} mention${count === 1 ? 's' : ''} them:`)
    : count === 0 ? 'No event in the feed was a match.'
    : count === 1 ? 'Based on this event:'
    : `Based on these ${count} events:`
  // What stands in for an answer while no model is connected.
  const matchedNote = 'The part of Yardbird that writes answers is not connected right now, so this is a plain word match over the upcoming events instead.'

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so answering or opening an event never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-ask', viewTransitionClass: 'page-title' }}>
          <h1>Ask</h1>
          <p className="subtitle">A question in your own words, answered from the upcoming events.</p>
        </div>
      </div>

      <form
        className="ask-form"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          placeholder="Any machine learning talks next week?"
          aria-label="Your question"
          disabled={busy}
        />
        <button type="submit" className="btn btn-primary" disabled={busy || !question.trim()}>
          {busy ? 'Thinking…' : 'Ask'}
        </button>
      </form>

      {!result && !busy && (
        <div className="ask-examples">
          {EXAMPLES.map((text) => (
            <button key={text} type="button" className="ask-example" onClick={() => submit(text)}>
              {text}
            </button>
          ))}
        </div>
      )}

      {error && <p className="error fade-in">Could not get an answer: {error}</p>}

      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {result && (
            <section className="ask-answer fade-in" aria-live="polite">
              <p className="ask-question muted">You asked: {result.question}</p>
              <p className="ask-text">{result.matched ? matchedNote : result.answer}</p>
              <p className="muted small">{basedOn}</p>
            </section>
          )}
          {events && events.length > 0 && (
            <EventList events={events} byDate={false} activeId={panel.event?.id} onChange={replaceEvent} />
          )}
        </div>

        {panel.isOpen && events && (
          <EventPanel
            event={panel.event}
            onClose={panel.close}
            onChange={(next) => replaceEvent(panel.event.id, next)}
          />
        )}
      </div>
    </>
  )
}
