// Discover: every upcoming event, in the order the backend returns it (the backend ranks
// per user; MVP: weight by liked sources), or grouped by day with "By date". The event
// panel opens beside the list.
//
// Multi-day events are not tiles here: they sit in a menu above the list and on each
// day's header (MultiDayMenu), and have their own page. They stay in `events`, so the
// panel can still open one.
import { useEffect, useMemo, useState } from 'react'
import api from '../api.js'
import EventList, { SortToggle, useByDate } from '../components/EventList.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import MultiDayMenu from '../components/MultiDayMenu.jsx'
import { isMultiDay } from '../format.js'
import { withViewTransition } from '../motion.js'

export default function Discover() {
  const [events, setEvents] = useState(null) // null until the first response
  const [error, setError] = useState(null)
  const [byDate, setByDate] = useByDate()
  const panel = useOpenEvent(events) // which event ?event=<id> points at, if any
  const [regular, multiDay] = useMemo(
    () => [events?.filter((e) => !isMultiDay(e)) ?? [], events?.filter(isMultiDay) ?? []],
    [events],
  )

  useEffect(() => {
    api
      .getFeed()
      .then((page) => setEvents(page.events))
      .catch((err) => setError(err.message))
  }, [])

  // A tile or the panel reports an event's new state here: the updated card, or null
  // to remove it from the list. Animated, so the tiles after a removed one glide up.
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
          <h1>Discover</h1>
          <p className="subtitle">Upcoming events around campus.</p>
        </div>
        <SortToggle byDate={byDate} onChange={setByDate} defaultLabel="For you" />
      </div>

      {/* Named, so view transitions leave it in place. */}
      <div className="toolbar" style={{ viewTransitionName: 'toolbar' }}>
        <MultiDayMenu events={multiDay} grouped />
      </div>

      {error && <p className="error fade-in">Could not load events: {error}</p>}
      {!events && !error && <p className="muted fade-in">Loading…</p>}
      {events && regular.length === 0 && <div className="placeholder fade-in">Nothing upcoming. Check back later.</div>}

      {/* The list and, when an event is open, its panel side by side (styles.css .split). */}
      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {regular.length > 0 && (
            <EventList
              events={regular}
              multiDay={multiDay}
              byDate={byDate}
              activeId={panel.event?.id}
              onChange={replaceEvent}
            />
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
