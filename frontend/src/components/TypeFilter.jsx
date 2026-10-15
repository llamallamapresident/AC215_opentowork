// Filter Discover by type: the event's main kind (academic, career, social, other), as
// opposed to its many finer tags (TagFilter). The Type button opens a short menu with one
// row per type and how many events have it; ticking types shows only those. They live in
// the URL as ?types=a,b (useFilters.js). `onChange(types, { animate })` takes the new list.
import { useMemo } from 'react'
import Dropdown from './Dropdown.jsx'
import { CheckIcon, ChevronIcon, TypeIcon } from './icons.jsx'
import { TYPES, prettyType, typeCounts } from '../filters.js'

/** The Type button and its menu. `events` is the whole feed, before any filter. */
export default function TypeFilter({ events, selected, onChange }) {
  const counts = useMemo(() => typeCounts(events), [events])

  const label = (
    <>
      <TypeIcon />
      Type
      {selected.length > 0 && <span className="count-badge">{selected.length}</span>}
      <ChevronIcon />
    </>
  )

  const toggle = (type) =>
    onChange(selected.includes(type) ? selected.filter((t) => t !== type) : [...selected, type], { animate: false })

  return (
    <Dropdown
      label={label}
      ariaLabel={`Filter by type${selected.length ? `, ${selected.length} selected` : ''}`}
      buttonClassName="btn btn-small toolbar-button"
      align="right"
      menuClassName="type-menu"
    >
      <h4 className="menu-heading">Show only these types</h4>
      <ul className="type-rows">
        {TYPES.map((type) => {
          const on = selected.includes(type)
          return (
            <li key={type}>
              <button type="button" className={`type-row${on ? ' on' : ''}`} aria-pressed={on} onClick={() => toggle(type)}>
                <span className={`type-dot type-dot-${type}`} aria-hidden="true" />
                <span className="type-name">{prettyType(type)}</span>
                <span className="tag-count">{counts[type]}</span>
                <span className="type-check" aria-hidden="true">
                  {on && <CheckIcon size={12} />}
                </span>
              </button>
            </li>
          )
        })}
      </ul>
      <p className="menu-note">Nothing ticked shows every type.</p>
    </Dropdown>
  )
}
