// My list: the events the user answered I'm Going or Maybe I'll Go to, soonest first, or grouped
// by day with "By date". This is the backend's /me/rsvps, which the design treats as the
// user's private list; the badge on each tile says which answer it was.
import api from '../api.js'
import { useEventList } from '../useEventList.js'
import EventList, { SortToggle, useByDate } from '../components/EventList.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'

const byStartTime = (a, b) => new Date(a.start_time) - new Date(b.start_time)

export default function MyList() {
  const { events, error, replaceEvent } = useEventList('mine', () => api.getMyList().then((list) => [...list].sort(byStartTime)))
  const [byDate, setByDate] = useByDate()
  const panel = useOpenEvent(events)

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so sorting or opening an event never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-mine', viewTransitionClass: 'page-title' }}>
          <h1>My list</h1>
          <p className="subtitle">Events you saved.</p>
        </div>
        <SortToggle byDate={byDate} onChange={setByDate} defaultLabel="Soonest" />
      </div>

      {error && <p className="error fade-in">Could not load your list: {error}</p>}
      {!events && !error && <p className="muted loading">Loading…</p>}
      {events && events.length === 0 && (
        <div className="placeholder fade-in">Nothing saved yet. Heart events on Discover, or press I'll Go! on Catalog.</div>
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
