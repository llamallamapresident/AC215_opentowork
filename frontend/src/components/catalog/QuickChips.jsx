// One-tap filters (filters.js QUICK_CHIPS): Top picks, Free, Food provided, This weekend,
// Saved. In person and Evenings are quick chips too, but they are also in the filter
// sheet (Format, Time of day), so they show here only while they are on, where they can
// be taken off again in one tap. Each is a toggle button; pressed means on. Top picks
// shows only once the recommender has tiers for the user. `which` picks the ones that
// are 'on', 'off' or 'all' (the phone's row puts the active ones first).
import { quickChips } from '../../filters.js'
import { SparkleIcon } from '../icons.jsx'

// In the filter sheet already: a chip only while on.
const ONLY_WHEN_ON = new Set(['in-person', 'evening'])

export default function QuickChips({ filters, personalized, onChange, which = 'all' }) {
  const chips = quickChips(personalized)
    .filter((chip) => !ONLY_WHEN_ON.has(chip.key) || chip.on(filters))
    .filter((chip) => which === 'all' || chip.on(filters) === (which === 'on'))
  return chips.map((chip) => {
    const on = chip.on(filters)
    return (
      <button
        key={chip.key}
        type="button"
        className={`chip cat-chip${chip.key === 'top' ? ' cat-chip-top' : ''}`}
        aria-pressed={on}
        title={chip.title}
        onClick={() => onChange(chip.toggle(filters))}
      >
        {chip.key === 'top' && <SparkleIcon size={13} />}
        {chip.label}
      </button>
    )
  })
}
