// Catalog's controls, above the list and the map.
//
// Wide screens, two rows: Search · When · Filters (n) · Sort (Date | For you, the list
// only); then the quick chips and the chips of other active filters. Phones, two rows:
// Search and a Filters button with its count; then one sideways scrolling row of chips:
// the date window, Reset (whenever something differs from the defaults: second, so it is
// always in sight however many chips are on), the active quick chips and other active
// filters, then the other quick chips. On wide screens Reset and the view (List | Map)
// sit on the results line below (Catalog.jsx), in the same place whatever is on, so
// neither wraps onto a row of its own; phones have the floating Map / List pill and Sort
// on that line instead.
//
// Every change is one URL update (useFilters). The map does not animate filter changes:
// a view transition would cross-fade the whole map for each tap.
import SearchBar from '../SearchBar.jsx'
import Segmented from '../Segmented.jsx'
import WhenMenu from './WhenMenu.jsx'
import QuickChips from './QuickChips.jsx'
import { ActiveChips, ResetButton } from './ActiveChips.jsx'
import { ListIcon, MapIcon, SlidersIcon } from '../icons.jsx'
import { filterCount } from '../../filters.js'

export const SORT_OPTIONS = [
  { value: 'date', label: 'Date' },
  { value: 'match', label: 'For you' },
]

/** List | Map, for the results line on wide screens. */
export function ViewSwitch({ view, update }) {
  return (
    <Segmented
      ariaLabel="View"
      size="sm"
      value={view}
      onChange={(value) => update({ view: value }, { animate: false })}
      options={[
        { value: 'list', label: 'List', icon: <ListIcon size={14} /> },
        { value: 'map', label: 'Map', icon: <MapIcon size={14} /> },
      ]}
      className="cat-seg cat-view-switch"
    />
  )
}

export default function FilterBar({ filters, sort, view, personalized, counts, dayCounts, update, reset, onOpenFilters, narrow }) {
  const n = filterCount(filters)
  const animate = view !== 'map'
  const change = (changes) => update(changes, { animate })
  const filtersLabel = n ? `Filters, ${n} on` : 'Filters'

  const search = (
    <div className="cat-search">
      <SearchBar query={filters.q} onChange={(q) => change({ q })} />
    </div>
  )
  const when = (chip) => (
    <WhenMenu chip={chip} value={filters.when} onChange={(value) => change({ when: value })} counts={counts?.when} dayCounts={dayCounts} />
  )
  const chipProps = { filters, personalized, onChange: change }

  if (narrow) {
    return (
      <div className="cat-bar cat-bar-phone" style={{ viewTransitionName: 'toolbar' }}>
        <div className="cat-row">
          {search}
          <button type="button" className="cat-filters-icon" aria-label={filtersLabel} title="Filters" onClick={onOpenFilters}>
            <SlidersIcon size={20} />
            {n > 0 && (
              <span className="cat-badge" aria-hidden="true">
                {n}
              </span>
            )}
          </button>
        </div>
        <div className="cat-scroller" role="group" aria-label="Quick filters">
          {when(true)}
          <ResetButton filters={filters} onReset={() => reset({ animate })} chip />
          <QuickChips {...chipProps} which="on" />
          <ActiveChips {...chipProps} />
          <QuickChips {...chipProps} which="off" />
        </div>
      </div>
    )
  }

  return (
    <div className="cat-bar" style={{ viewTransitionName: 'toolbar' }}>
      <div className="cat-row">
        {search}
        {when(false)}
        <button type="button" className={`btn btn-small cat-tool${n ? ' cat-tool-on' : ''}`} aria-label={filtersLabel} onClick={onOpenFilters}>
          <SlidersIcon />
          Filters
          {n > 0 && (
            <span className="cat-badge" aria-hidden="true">
              {n}
            </span>
          )}
        </button>
        {view === 'list' && (
          <Segmented ariaLabel="Sort" size="sm" value={sort} onChange={(value) => update({ sort: value })} options={SORT_OPTIONS} className="cat-seg" />
        )}
      </div>
      <div className="cat-chips" role="group" aria-label="Quick filters">
        <QuickChips {...chipProps} />
        <ActiveChips {...chipProps} />
      </div>
    </div>
  )
}
