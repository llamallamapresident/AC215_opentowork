// Filter Discover by type: the event's main kind (academic, career, social, other), as
// opposed to its many finer tags (TagFilter). The Type button opens a short menu with one
// row per type and how many events have it, and two choices per row: Only (show just the
// types marked so) and Hide (never show it). A type is in at most one of the two. They
// live in the URL as ?types= and ?hide_types= (useFilters.js).
import { useMemo } from 'react'
import Dropdown from './Dropdown.jsx'
import { CheckIcon, ChevronIcon, EyeOffIcon, TypeIcon } from './icons.jsx'
import { TYPES, prettyType, toggleIn, typeCounts } from '../filters.js'

/** The Type button and its menu. `events` is the whole feed, before any filter. */
export default function TypeFilter({ events, filters, update }) {
  const counts = useMemo(() => typeCounts(events), [events])
  const { types, hideTypes } = filters
  const active = types.length + hideTypes.length

  const label = (
    <>
      <TypeIcon />
      Type
      {active > 0 && <span className="count-badge">{active}</span>}
      <ChevronIcon />
    </>
  )

  function pick(type, where) {
    const { show, hide } = toggleIn(type, where, { show: types, hide: hideTypes })
    update({ types: show, hideTypes: hide }, { animate: false })
  }

  return (
    <Dropdown
      label={label}
      ariaLabel={`Filter by type${active ? `, ${active} set` : ''}`}
      buttonClassName="btn btn-small toolbar-button"
      align="right"
      menuClassName="type-menu"
    >
      <h4 className="menu-heading">Types</h4>
      <ul className="type-rows">
        {TYPES.map((type) => {
          const only = types.includes(type)
          const hidden = hideTypes.includes(type)
          return (
            <li key={type} className={`type-row${hidden ? ' type-row-hidden' : ''}`}>
              <span className={`type-dot type-dot-${type}`} aria-hidden="true" />
              <span className="type-name">{prettyType(type)}</span>
              <span className="tag-count">{counts[type]}</span>
              <span className="choice-pair" role="group" aria-label={prettyType(type)}>
                <button type="button" className={`choice${only ? ' choice-only' : ''}`} aria-pressed={only} onClick={() => pick(type, 'show')}>
                  <CheckIcon size={11} /> Only
                </button>
                <button type="button" className={`choice${hidden ? ' choice-hide' : ''}`} aria-pressed={hidden} onClick={() => pick(type, 'hide')}>
                  <EyeOffIcon size={12} /> Hide
                </button>
              </span>
            </li>
          )
        })}
      </ul>
      <p className="menu-note">Only shows just the types marked so. Hide keeps a type out of your feed.</p>
    </Dropdown>
  )
}
