// Discover: every upcoming event, in the order the backend returns it (the backend ranks
// per user; MVP: weight by liked sources), or grouped by day with "By date". The event
// panel opens beside the list.
import { useEffect, useState } from 'react'
import api from '../api.js'
import EventList, { SortToggle, useByDate } from '../components/EventList.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import { withViewTransition } from '../motion.js'

export default function Discover() {
  const [events, setEvents] = useState(null) // null until the first response
  const [error, setError] = useState(null)
  const [byDate, setByDate] = useByDate()
  const panel = useOpenEvent(events) // which event ?event=<id> points at, if any

  useEffect(() => {
    api
      .getFeed()
      .then((page) => setEvents(page.events))
      .catch((err) => setError(err.message))
  }, [])

  // A tile or the panel reports an event's new state here: the updated card, or null
  // to remove it from the list. Animated, so the tiles after a removed one glide up.
  function replaceEvent(id, next) {
    withViewTransition(() =>
      setEvents((list) => (next ? list.map((e) => (e.id === id ? next : e)) : list.filter((e) => e.id !== id))),
    )
  }

  return (
    <>
      <div className="page-head">
        {/* Named, so the title glides with the page instead of cross-fading (styles.css). */}
        <div style={{ viewTransitionName: 'page-title' }}>
          <h1>Discover</h1>
          <p className="subtitle">{byDate ? 'Upcoming events, day by day.' : 'Upcoming events, ranked for you.'}</p>
        </div>
        <SortToggle byDate={byDate} onChange={setByDate} defaultLabel="For you" />
      </div>

      {error && <p className="error fade-in">Could not load events: {error}</p>}
      {!events && !error && <p className="muted fade-in">Loading…</p>}
      {events && events.length === 0 && <div className="placeholder fade-in">Nothing upcoming. Check back later.</div>}

      {/* The list and, when an event is open, its panel side by side (styles.css .split). */}
      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {events && events.length > 0 && (
            <EventList events={events} byDate={byDate} activeId={panel.event?.id} onChange={replaceEvent} />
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
