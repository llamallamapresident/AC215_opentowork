// My list: the events the user answered Must go or Might go to, soonest first. This is
// the backend's /me/rsvps, which the design treats as the user's private list; the
// badge on each tile says which answer it was.
import { useEffect, useState } from 'react'
import api from '../api.js'
import EventTile from '../components/EventTile.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'

const byStartTime = (a, b) => new Date(a.start_time) - new Date(b.start_time)

export default function MyList() {
  const [events, setEvents] = useState(null) // null until the first response
  const [error, setError] = useState(null)
  const panel = useOpenEvent(events)

  useEffect(() => {
    api
      .getMyList()
      .then((list) => setEvents([...list].sort(byStartTime)))
      .catch((err) => setError(err.message))
  }, [])

  // The updated card stays in place; null (Remove, Not for me) drops it from the list.
  function replaceEvent(id, next) {
    setEvents((list) => (next ? list.map((e) => (e.id === id ? next : e)) : list.filter((e) => e.id !== id)))
  }

  return (
    <>
      <h1>My list</h1>
      <p className="subtitle">Events you saved. Soonest first.</p>

      {error && <p className="error">Could not load your list: {error}</p>}
      {!events && !error && <p className="muted">Loading…</p>}
      {events && events.length === 0 && (
        <div className="placeholder">Nothing saved yet. Mark something Must go or Might go on Discover.</div>
      )}
      {events && events.length > 0 && (
        <div className="grid">
          {events.map((event) => (
            <EventTile key={event.id} event={event} mode="mine" onChange={(next) => replaceEvent(event.id, next)} />
          ))}
        </div>
      )}

      {panel.isOpen && events && (
        <EventPanel
          event={panel.event}
          onClose={panel.close}
          onChange={(next) => replaceEvent(panel.event.id, next)}
        />
      )}
    </>
  )
}
