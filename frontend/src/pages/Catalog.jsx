// Catalog: every upcoming event, in the order the backend returns it (the backend ranks
// per user; MVP: weight by liked sources), or grouped by day with "By date". The event
// panel opens beside the list. The swipe deck at /discover shows the same feed one card
// at a time; this page is where to search, filter and compare.
//
// Multi-day events are not tiles here: they sit in a menu above the list and on each
// day's header (MultiDayMenu), and have their own page. They stay in `events`, so the
// panel can still open one.
//
// The search (?q=) and the type and tag filters (show only, or hide) narrow both the
// tiles and the multi-day menus (useFilters.js). Results show in either order, For you or
// By date.
//
// Jump to day (JumpToDay) switches to By date and scrolls to the picked day's header.
import { useEffect, useMemo, useState } from 'react'
import api from '../api.js'
import { useEventList } from '../useEventList.js'
import EventList, { SortToggle, useByDate } from '../components/EventList.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import MultiDayMenu from '../components/MultiDayMenu.jsx'
import FilterChips from '../components/FilterChips.jsx'
import JumpToDay from '../components/JumpToDay.jsx'
import SearchBar from '../components/SearchBar.jsx'
import TagFilter from '../components/TagFilter.jsx'
import TypeFilter from '../components/TypeFilter.jsx'
import { isFiltering, matchesFilters } from '../filters.js'
import { groupByDay, isMultiDay, jumpTarget } from '../format.js'
import { useFilters } from '../useFilters.js'

export default function Catalog() {
  const { events, error, replaceEvent } = useEventList('feed', () => api.getFeed().then((page) => page.events))
  const [byDate, setByDate] = useByDate()
  const panel = useOpenEvent(events) // which event ?event=<id> points at, if any
  const { filters, update, clearAll } = useFilters()
  const filtering = isFiltering(filters)
  const [regular, multiDay] = useMemo(() => {
    const shown = (events ?? []).filter((e) => matchesFilters(e, filters))
    return [shown.filter((e) => !isMultiDay(e)), shown.filter(isMultiDay)]
  }, [events, filters])

  // Jump to day: show By date, then, once that has rendered, glide to the day's header
  // (or the next day with events) and flash it.
  const [jump, setJump] = useState(null)
  function jumpTo(key) {
    if (!byDate) setByDate(true, { animate: false })
    setJump({ key }) // a new object, so picking the same day twice still jumps
  }
  useEffect(() => {
    if (!jump || !byDate) return
    setJump(null)
    const target = jumpTarget(groupByDay(regular), jump.key)
    const header = target && document.getElementById(`day-${target}`)
    if (!header) return
    const smooth = !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    header.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' })
    header.classList.remove('day-flash')
    void header.offsetWidth // restart the animation if it is still on
    header.classList.add('day-flash')
  }, [jump, byDate, regular])

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so sorting or opening an event never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-catalog', viewTransitionClass: 'page-title' }}>
          <h1>Catalog</h1>
          <p className="subtitle">Every upcoming event around campus.</p>
        </div>
        <SortToggle byDate={byDate} onChange={setByDate} defaultLabel="For you" />
      </div>

      {/* Named, so view transitions leave it in place. */}
      <div className="toolbar" style={{ viewTransitionName: 'toolbar' }}>
        <SearchBar query={filters.q} onChange={(q) => update({ q })} />
        <TypeFilter events={events ?? []} filters={filters} update={update} />
        <TagFilter events={events ?? []} filters={filters} update={update} />
        <JumpToDay events={regular} onJump={jumpTo} />
        <MultiDayMenu events={multiDay} grouped />
        <FilterChips filters={filters} update={update} />
      </div>

      {events && filtering && regular.length + multiDay.length > 0 && (
        <p className="results-line fade-in" key={`${regular.length}-${multiDay.length}`}>
          {regular.length} {regular.length === 1 ? 'event' : 'events'}
          {multiDay.length > 0 && ` and ${multiDay.length} multi-day`}
          {` ${regular.length + multiDay.length === 1 ? 'matches' : 'match'}`}
          {filters.q.trim() ? ` “${filters.q.trim()}” and your filters` : ' your filters'}
          <button type="button" className="link-button" onClick={clearAll}>
            Clear all
          </button>
        </p>
      )}

      {error && <p className="error fade-in">Could not load events: {error}</p>}
      {!events && !error && <p className="muted loading">Loading…</p>}
      {events && regular.length === 0 && (
        <div className="placeholder fade-in">
          {filtering ? 'No events match. Try fewer words, or other types or tags.' : 'Nothing upcoming. Check back later.'}
        </div>
      )}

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
