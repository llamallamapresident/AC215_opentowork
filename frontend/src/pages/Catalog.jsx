// Catalog: every upcoming event, to search, filter and compare, as a list or (?view=map)
// on a map. The swipe deck at / shows the same feed one card at a time.
//
// One filter state for both views, in the URL (useFilters.js; the model and its
// parameters are in filters.js), built on the taxonomy. Defaults: the next 2 weeks,
// everything else open, sorted by date. A bare /catalog puts back where the user left the
// page this session.
//
// List view: Date groups the tiles under sticky day headers ("Happening now" first); For
// you (?sort=match) is one grid by match tier, then score; while searching, For you puts
// the best answers first (filters.js searchRank: whole words in the title, then whole
// words anywhere, then word starts) in one grid. Multi-day events sit in a collapsed
// strip above the list. When the date window hides matches, the end of the list says how
// many and offers all dates. The event panel opens beside the list (?event=<id>), which
// is then one column of tiles.
//
// The results line under the toolbar says how many match and, on wide screens, holds
// Reset (whenever a filter differs from the defaults) and List | Map: one fixed place for
// both, whatever the chips above do (phones keep Reset second in the chip row). Every count (the line, the date presets, the
// calendar, the sheet's button) counts an event on each day any part of it is on.
//
// A refresh that fails over the list from earlier keeps it on screen under a small
// "Couldn't refresh · Retry" (useEventList refreshFailed, components/RefreshNotice).
// On phones List / Map is a floating pill that steps aside while the list scrolls down
// and comes back on the way up.
//
// Map view: the same matches as pins on a full-height map (components/catalog/CatalogMap),
// with the panel as a sheet over it.
//
// ?event=<id> is looked up in the whole feed, whatever the filters, so a link to any
// upcoming event opens it (Discover's "More", a shared link).
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { loadFeed, useEventList } from '../useEventList.js'
import { useFilters } from '../useFilters.js'
import EventList from '../components/EventList.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import FilterBar, { SORT_OPTIONS, ViewSwitch } from '../components/catalog/FilterBar.jsx'
import { ResetButton } from '../components/catalog/ActiveChips.jsx'
import RefreshNotice from '../components/RefreshNotice.jsx'
import FilterSheet from '../components/catalog/FilterSheet.jsx'
import MultiDayStrip from '../components/catalog/MultiDayStrip.jsx'
import CatalogMap from '../components/catalog/CatalogMap.jsx'
import { useNarrow } from '../components/catalog/useNarrow.js'
import { ListIcon, MapIcon } from '../components/icons.jsx'
import {
  bySearchRank,
  catalogView,
  contextualCounts,
  dateOrder,
  eventsPerDay,
  filterContext,
  forYouOrder,
  isDayKey,
  isDefault,
  isPersonalized,
  matchesFilters,
  queryWords,
  shortDayName,
  whenLabel,
  whenPhrase,
} from '../filters.js'
import '../styles/catalog.css'

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

/** What the results line counts: events, or under the match filter, what it keeps. */
function countText(n, match, personalized) {
  if (personalized && match === 'top') return n === 1 ? '1 top pick' : `${n} top picks`
  if (personalized && match === 'good') return n === 1 ? '1 good match' : `${n} good matches`
  return plural(n, 'event')
}

/** The window as the results line says it: "next 2 weeks", "today", "Sat Nov 21". */
function windowText(when) {
  const label = whenLabel(when)
  return isDayKey(when) ? label : label[0].toLowerCase() + label.slice(1)
}

/** True while the page is scrolled down and the last move was down: the phone's floating
 *  Map pill steps aside then, and comes back on the way up or near the top. */
function useScrollingDown(enabled) {
  const [down, setDown] = useState(false)
  useEffect(() => {
    if (!enabled) {
      setDown(false)
      return undefined
    }
    let lastY = window.scrollY
    let frame = 0
    const check = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const y = window.scrollY
        if (Math.abs(y - lastY) < 8) return // a finger's jitter is not a direction
        setDown(y > lastY && y > 160)
        lastY = y
      })
    }
    window.addEventListener('scroll', check, { passive: true })
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('scroll', check)
    }
  }, [enabled])
  return down
}

export default function Catalog() {
  const { events, error, refreshFailed, retrying, reload, replaceEvent } = useEventList('feed', loadFeed)
  const { filters, sort, view, update, reset } = useFilters()
  const [, setParams] = useSearchParams()
  const narrow = useNarrow()
  const panel = useOpenEvent(events) // the whole feed: a filtered-out event still opens
  const [sheetOpen, setSheetOpen] = useState(false)
  const personalized = isPersonalized(events)
  const loaded = Array.isArray(events)
  const pillAway = useScrollingDown(narrow && view === 'list')
  const searching = queryWords(filters.q).length > 0

  const { cat, counts, dayCounts } = useMemo(() => {
    const now = new Date()
    const list = events ?? []
    const opts = { now, personalized }
    const ctx = filterContext(filters, opts)
    // The calendar's numbers: events that pass every filter but the date window, on each
    // day they are on (the presets' rule, so a day's number is what picking it shows).
    const anyDay = list.filter((e) => matchesFilters(e, filters, ctx, ['when']))
    return {
      cat: catalogView(list, filters, opts),
      counts: contextualCounts(list, filters, opts),
      dayCounts: eventsPerDay(anyDay, now),
    }
  }, [events, filters, personalized])
  // For you while searching: the best answers first, then the tiers.
  const tiles = useMemo(
    () => (sort === 'match' ? bySearchRank(forYouOrder(cat.tiles), filters.q) : dateOrder(cat.tiles)),
    [cat.tiles, sort, filters.q],
  )
  // The map frames its pins again only when the filters change, never on a decision.
  const fitKey = useMemo(() => JSON.stringify(filters), [filters])
  const animate = view !== 'map'

  function openEvent(id) {
    setParams((next) => {
      next.set('event', id)
      return next
    })
  }

  const head = (
    <div className="page-head cat-head">
      {/* Named, and its text fixed for the page, so sorting or opening an event never redraws it. */}
      <div style={{ viewTransitionName: 'page-title-catalog', viewTransitionClass: 'page-title' }}>
        <h1>Catalog</h1>
        <p className="subtitle">Every upcoming event around campus.</p>
      </div>
    </div>
  )

  const bar = (
    <FilterBar
      filters={filters}
      sort={sort}
      view={view}
      personalized={personalized}
      counts={loaded ? counts : null}
      dayCounts={dayCounts}
      update={update}
      reset={reset}
      onOpenFilters={() => setSheetOpen(true)}
      narrow={narrow}
    />
  )

  const results = (
    <div className="cat-results">
      <p className="cat-results-count" aria-live="polite">
        {loaded ? (
          <>
            <strong>{countText(cat.matches.length, filters.match, personalized)}</strong> · {windowText(filters.when)}
          </>
        ) : (
          <span className="cat-skel-text" aria-hidden="true" />
        )}
      </p>
      {!narrow && <ResetButton filters={filters} onReset={() => reset({ animate })} label="Reset filters" />}
      {!narrow && <ViewSwitch view={view} update={update} />}
      {narrow && view === 'list' && (
        <label className="cat-sort-select">
          <span>Sort:</span>
          <select value={sort} onChange={(e) => update({ sort: e.target.value })}>
            {SORT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {loaded && filters.match !== 'all' && !personalized && (
        <p className="cat-note">Top picks and good matches need a few ratings on Discover first, so this shows every event.</p>
      )}
      {loaded && view === 'list' && sort === 'match' && !personalized && (
        <p className="cat-note">For you starts with what's popular on campus. Rate a few events on Discover to make it yours.</p>
      )}
    </div>
  )

  const sheet = (
    <FilterSheet
      open={sheetOpen}
      onClose={() => setSheetOpen(false)}
      events={events ?? []}
      filters={filters}
      sort={sort}
      personalized={personalized}
      narrow={narrow}
      onApply={(draft, nextSort) => {
        setSheetOpen(false)
        update({ ...draft, sort: nextSort }, { animate })
      }}
    />
  )

  // Phones: List / Map as a floating pill over the content, clear of the tab bar.
  const pill = narrow && (
    <button
      type="button"
      className={`cat-view-pill${pillAway ? ' cat-view-pill-away' : ''}`}
      tabIndex={pillAway ? -1 : undefined}
      aria-hidden={pillAway || undefined}
      onClick={() => update({ view: view === 'map' ? 'list' : 'map' }, { animate: false })}
    >
      {view === 'map' ? <ListIcon size={16} /> : <MapIcon size={16} />}
      {view === 'map' ? 'List' : 'Map'}
    </button>
  )

  if (view === 'map') {
    return (
      <div className="map-view">
        <div className="map-view-head">
          {head}
          {bar}
          {results}
        </div>
        <CatalogMap
          events={cat.matches}
          fitKey={fitKey}
          onPick={openEvent}
          onReset={() => reset({ animate: false })}
          canReset={!isDefault(filters)}
          state={error && !loaded ? 'error' : loaded ? 'ready' : 'loading'}
          onRetry={reload}
        />
        {pill}
        <EventPanel
          variant="overlay"
          open={panel.isOpen && loaded}
          event={panel.event}
          onClose={panel.close}
          onChange={(next) => replaceEvent(panel.event.id, next)}
        />
        {sheet}
      </div>
    )
  }

  const nothing = loaded && cat.matches.length === 0

  return (
    <>
      {head}
      {bar}
      {results}

      {refreshFailed && <RefreshNotice onRetry={reload} retrying={retrying} />}
      {error && !loaded && (
        <div className="placeholder cat-state fade-in" role="alert">
          <p className="cat-state-title">Couldn't load events</p>
          <p>Check your connection, then try again.</p>
          <button type="button" className="btn btn-small" onClick={reload} disabled={retrying}>
            {retrying ? 'Trying again…' : 'Try again'}
          </button>
        </div>
      )}
      {!loaded && !error && <Skeleton />}

      {loaded && <MultiDayStrip events={cat.multiDay} startOpen={cat.tiles.length === 0} />}

      {nothing && (
        <EmptyState
          filters={filters}
          personalized={personalized}
          hidden={cat.hidden.count}
          good={counts.match.good}
          feedEmpty={events.length === 0}
          update={(changes) => update(changes)}
          reset={() => reset()}
        />
      )}

      {/* The list and, when an event is open, its panel side by side (styles.css .split). */}
      <div className={`split${panel.isOpen && loaded ? ' split-open' : ''}`}>
        <div className="split-list">
          {tiles.length > 0 && (
            <EventList
              events={tiles}
              byDate={sort === 'date'}
              byTier={sort === 'match' && personalized && !searching}
              activeId={panel.event?.id}
              onChange={replaceEvent}
              showMatch={personalized}
            />
          )}
          {loaded && !nothing && cat.hidden.count > 0 && (
            <p className="cat-end">
              {cat.hidden.count} more {cat.hidden.after ? `after ${shortDayName(cat.hidden.after)}` : 'on other dates'}
              <span aria-hidden="true"> · </span>
              <button type="button" className="link-button cat-end-action" onClick={() => update({ when: 'any' })}>
                Show all dates
              </button>
            </p>
          )}
        </div>

        {panel.isOpen && loaded && (
          <EventPanel event={panel.event} onClose={panel.close} onChange={(next) => replaceEvent(panel.event.id, next)} />
        )}
      </div>
      {pill}
      {sheet}
    </>
  )
}

/** Tiles' shapes while the feed loads, so nothing jumps when it lands. */
function Skeleton() {
  return (
    <>
      <p className="sr-only" role="status">
        Loading events…
      </p>
      <div className="grid cat-skeleton" aria-hidden="true">
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className="cat-skel-tile">
            <span className="cat-skel-thumb" />
            <span className="cat-skel-lines">
              <span />
              <span />
              <span />
            </span>
          </div>
        ))}
      </div>
    </>
  )
}

/** Nothing matches: say what was asked for, and offer only the ways out that lead
 *  somewhere (`good`: how many good matches the other filters leave). */
function EmptyState({ filters, personalized, hidden, good, feedEmpty, update, reset }) {
  if (feedEmpty) {
    return (
      <div className="placeholder cat-state fade-in">
        <p className="cat-state-title">Nothing upcoming yet</p>
        <p>New events arrive every morning. Check back soon.</p>
      </div>
    )
  }
  const phrase = whenPhrase(filters.when)
  const byMatch = personalized && filters.match !== 'all'
  const query = filters.q.trim()
  const what = byMatch ? (filters.match === 'top' ? 'top picks' : 'good matches') : 'events'
  const title = query
    ? `No ${what} match “${query}”${phrase ? ` ${phrase}` : ''}`
    : byMatch
      ? `No ${what}${phrase ? ` ${phrase}` : ' yet'}`
      : `No events match these filters${phrase ? ` ${phrase}` : ''}`
  const onlySearch = Boolean(query) && isDefault({ ...filters, q: '' })
  const hint =
    hidden > 0
      ? `${plural(hidden, 'more event')} on other dates.`
      : query
        ? 'Check the spelling, or try fewer words.'
        : 'Try fewer filters, or another date.'
  return (
    <div className="placeholder cat-state fade-in" role="status">
      <p className="cat-state-title">{title}</p>
      <p>{hint}</p>
      <div className="cat-state-actions">
        {byMatch && filters.match === 'top' && good > 0 && (
          <button type="button" className="btn btn-small" onClick={() => update({ match: 'good' })}>
            Show good matches
          </button>
        )}
        {filters.when !== 'any' && hidden > 0 && (
          <button type="button" className="btn btn-small" onClick={() => update({ when: 'any' })}>
            Any date
          </button>
        )}
        {query && !onlySearch && (
          <button type="button" className="btn btn-small" onClick={() => update({ q: '' })}>
            Clear search
          </button>
        )}
        {!isDefault(filters) && (
          <button type="button" className="btn btn-small btn-primary" onClick={reset}>
            {onlySearch ? 'Clear search' : 'Reset filters'}
          </button>
        )}
      </div>
    </div>
  )
}
