// Multi-day: the exhibitions, festivals and conferences that run for days, which Discover
// keeps out of its tiles (MultiDayMenu). Two sections: Happening now, the soonest to end
// first, and Coming up, the soonest to start first. Same tiles and panel as Discover, from
// the same feed, and the same search, type and tag filters (useFilters.js), with the menus
// counting multi-day events only.
import { useMemo } from 'react'
import api from '../api.js'
import { useEventList } from '../useEventList.js'
import { useFilters } from '../useFilters.js'
import EventTile from '../components/EventTile.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import FilterChips from '../components/FilterChips.jsx'
import SearchBar from '../components/SearchBar.jsx'
import TagFilter from '../components/TagFilter.jsx'
import TypeFilter from '../components/TypeFilter.jsx'
import { isFiltering, matchesFilters } from '../filters.js'
import { isMultiDay, splitByRunning } from '../format.js'

export default function MultiDay() {
  // The same feed as Discover (and remembered with it), narrowed to multi-day events.
  const { events: feed, error, replaceEvent } = useEventList('feed', () => api.getFeed().then((page) => page.events))
  const events = useMemo(() => feed?.filter(isMultiDay) ?? null, [feed])
  const panel = useOpenEvent(events) // every multi-day event, so a filtered-out one still opens
  const { filters, update, clearAll } = useFilters()
  const filtering = isFiltering(filters)
  const shown = useMemo(() => events?.filter((e) => matchesFilters(e, filters)) ?? [], [events, filters])

  const sections = useMemo(() => {
    const { running, upcoming } = splitByRunning(shown)
    return [
      { key: 'now', title: 'Happening now', subtitle: 'Already running, ending soonest first', events: running },
      { key: 'upcoming', title: 'Coming up', subtitle: 'Starting soonest first', events: upcoming },
    ].filter((section) => section.events.length > 0)
  }, [shown])

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so opening an event never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-multiday', viewTransitionClass: 'page-title' }}>
          <h1>Multi-day</h1>
          <p className="subtitle">Exhibitions, festivals and conferences that run for days.</p>
        </div>
      </div>

      {/* Named, so view transitions leave it in place. */}
      <div className="toolbar" style={{ viewTransitionName: 'toolbar' }}>
        <SearchBar query={filters.q} onChange={(q) => update({ q })} />
        <TypeFilter events={events ?? []} filters={filters} update={update} />
        <TagFilter events={events ?? []} filters={filters} update={update} />
        <FilterChips filters={filters} update={update} />
      </div>

      {events && filtering && shown.length > 0 && (
        <p className="results-line fade-in" key={shown.length}>
          {shown.length} multi-day {shown.length === 1 ? 'event' : 'events'}
          {` ${shown.length === 1 ? 'matches' : 'match'}`}
          {filters.q.trim() ? ` “${filters.q.trim()}” and your filters` : ' your filters'}
          <button type="button" className="link-button" onClick={clearAll}>
            Clear all
          </button>
        </p>
      )}

      {error && <p className="error fade-in">Could not load events: {error}</p>}
      {!events && !error && <p className="muted loading">Loading…</p>}
      {events && shown.length === 0 && (
        <div className="placeholder fade-in">
          {filtering ? 'No multi-day events match. Try fewer words, or other types or tags.' : 'No multi-day events coming up.'}
        </div>
      )}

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
                  ...section.events.map((event, i) => (
                    <EventTile
                      key={event.id}
                      event={event}
                      active={panel.event?.id === event.id}
                      onChange={(next) => replaceEvent(event.id, next)}
                      surface="multiday"
                      position={i}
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
