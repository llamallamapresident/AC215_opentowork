// My list: the events the user answered Must go or Might go to, soonest first, or grouped
// by day with "By date". This is the backend's /me/rsvps, which the design treats as the
// user's private list; the badge on each tile says which answer it was.
import { useEffect, useState } from 'react'
import api from '../api.js'
import EventList, { SortToggle, useByDate } from '../components/EventList.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import { withViewTransition } from '../motion.js'

const byStartTime = (a, b) => new Date(a.start_time) - new Date(b.start_time)

export default function MyList() {
  const [events, setEvents] = useState(null) // null until the first response
  const [error, setError] = useState(null)
  const [byDate, setByDate] = useByDate()
  const panel = useOpenEvent(events)

  useEffect(() => {
    api
      .getMyList()
      .then((list) => setEvents([...list].sort(byStartTime)))
      .catch((err) => setError(err.message))
  }, [])

  // The updated card stays in place; null (Remove, Not for me) drops it from the list,
  // and the tiles after it glide up.
  // An update in place (a status icon, the heart) animates on its own, without a
  // whole-page transition.
  function replaceEvent(id, next) {
    if (next) setEvents((list) => list.map((e) => (e.id === id ? next : e)))
    else withViewTransition(() => setEvents((list) => list.filter((e) => e.id !== id)))
  }

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so sorting or opening an event never redraws it. */}
        <div style={{ viewTransitionName: 'page-title' }}>
          <h1>My list</h1>
          <p className="subtitle">Events you saved.</p>
        </div>
        <SortToggle byDate={byDate} onChange={setByDate} defaultLabel="Soonest" />
      </div>

      {error && <p className="error fade-in">Could not load your list: {error}</p>}
      {!events && !error && <p className="muted fade-in">Loading…</p>}
      {events && events.length === 0 && (
        <div className="placeholder fade-in">Nothing saved yet. Mark something Must go or Might go on Discover.</div>
      )}

      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {events && events.length > 0 && (
            <EventList events={events} byDate={byDate} mode="mine" activeId={panel.event?.id} onChange={replaceEvent} />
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
