// Discover: every upcoming event, in the order the backend returns it. The backend
// ranks per user (MVP: weight by liked sources); this page never sorts.
import { useEffect, useState } from 'react'
import api from '../api.js'
import EventTile from '../components/EventTile.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'

export default function Discover() {
  const [events, setEvents] = useState(null) // null until the first response
  const [error, setError] = useState(null)
  const panel = useOpenEvent(events) // which event ?event=<id> points at, if any

  useEffect(() => {
    api
      .getFeed()
      .then((page) => setEvents(page.events))
      .catch((err) => setError(err.message))
  }, [])

  // A tile or the panel reports an event's new state here: the updated card, or null
  // to remove it from the list.
  function replaceEvent(id, next) {
    setEvents((list) => (next ? list.map((e) => (e.id === id ? next : e)) : list.filter((e) => e.id !== id)))
  }

  return (
    <>
      <h1>Discover</h1>
      <p className="subtitle">Upcoming events, ranked for you.</p>

      {error && <p className="error">Could not load events: {error}</p>}
      {!events && !error && <p className="muted">Loading…</p>}
      {events && events.length === 0 && <div className="placeholder">Nothing upcoming. Check back later.</div>}
      {/* The list and, when an event is open, its panel side by side (styles.css .split). */}
      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {events && events.length > 0 && (
            <div className="grid">
              {events.map((event) => (
                <EventTile
                  key={event.id}
                  event={event}
                  active={panel.event?.id === event.id}
                  onChange={(next) => replaceEvent(event.id, next)}
                />
              ))}
            </div>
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
