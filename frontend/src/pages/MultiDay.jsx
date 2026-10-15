// Multi-day: the exhibitions, festivals and conferences that run for days, which Discover
// keeps out of its tiles (MultiDayMenu). Two sections: Happening now, the soonest to end
// first, and Coming up, the soonest to start first. Same tiles and panel as Discover, from
// the same feed.
import { useMemo } from 'react'
import api from '../api.js'
import { useEventList } from '../useEventList.js'
import EventTile from '../components/EventTile.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import { isMultiDay, splitByRunning } from '../format.js'

export default function MultiDay() {
  // The same feed as Discover (and remembered with it), narrowed to multi-day events.
  const { events: feed, error, replaceEvent } = useEventList('feed', () => api.getFeed().then((page) => page.events))
  const events = useMemo(() => feed?.filter(isMultiDay) ?? null, [feed])
  const panel = useOpenEvent(events)

  const sections = useMemo(() => {
    if (!events) return []
    const { running, upcoming } = splitByRunning(events)
    return [
      { key: 'now', title: 'Happening now', subtitle: 'Already running, ending soonest first', events: running },
      { key: 'upcoming', title: 'Coming up', subtitle: 'Starting soonest first', events: upcoming },
    ].filter((section) => section.events.length > 0)
  }, [events])

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so opening an event never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-multiday', viewTransitionClass: 'page-title' }}>
          <h1>Multi-day</h1>
          <p className="subtitle">Exhibitions, festivals and conferences that run for days.</p>
        </div>
      </div>

      {error && <p className="error fade-in">Could not load events: {error}</p>}
      {!events && !error && <p className="muted loading">Loading…</p>}
      {events && events.length === 0 && <div className="placeholder fade-in">No multi-day events coming up.</div>}

      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {sections.length > 0 && (
            <div className="event-list">
              <div className="grid">
                {sections.flatMap((section) => [
                  <header key={`section-${section.key}`} className="day-header">
                    <h2>{section.title}</h2>
                    <span className="day-subtitle">{section.subtitle}</span>
                    <span className="day-count">
                      {section.events.length} {section.events.length === 1 ? 'event' : 'events'}
                    </span>
                  </header>,
                  ...section.events.map((event) => (
                    <EventTile
                      key={event.id}
                      event={event}
                      active={panel.event?.id === event.id}
                      onChange={(next) => replaceEvent(event.id, next)}
                    />
                  )),
                ])}
              </div>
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
