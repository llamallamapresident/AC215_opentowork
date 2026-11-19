// The filters in force that have no quick chip on screen (filters.js activeChips): a type,
// an organizer, Walk-ins welcome… each with an × that takes it off. And Reset, whenever
// anything differs from the defaults, which puts every filter back in one update (Catalog
// shows it on the results line, under the chips, where it never wraps away).
import { activeChips, isDefault } from '../../filters.js'
import { CloseIcon, ResetIcon } from '../icons.jsx'

export function ActiveChips({ filters, personalized, onChange }) {
  return activeChips(filters, personalized).map((chip) => (
    <button
      key={chip.key}
      type="button"
      className={`chip cat-chip cat-chip-active${chip.group === 'types' ? ` chip-type-${chip.value}` : ''}`}
      aria-label={`Remove filter: ${chip.label}`}
      title="Remove this filter"
      onClick={() => onChange(chip.remove)}
    >
      {chip.label}
      <CloseIcon size={12} />
    </button>
  ))
}

/** Reset, shown only while something differs from the defaults; `chip` draws it as one
 *  of the phone's chips. */
export function ResetButton({ filters, onReset, className = '', label = 'Reset', chip = false }) {
  if (isDefault(filters)) return null
  const look = chip ? 'chip cat-chip cat-reset-chip' : 'btn btn-small btn-ghost cat-reset'
  return (
    <button type="button" className={`${look} ${className}`} onClick={onReset} title="Put every filter back to its default">
      <ResetIcon size={14} />
      {label}
    </button>
  )
}
