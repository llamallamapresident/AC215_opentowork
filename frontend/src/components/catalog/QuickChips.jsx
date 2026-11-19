// One-tap filters (filters.js QUICK_CHIPS): Top picks, Free, Food provided, In person,
// Evenings, This weekend, Saved. Each is a toggle button; pressed means on. Top picks
// shows only once the recommender has tiers for the user. `which` picks the ones that are
// 'on', 'off' or 'all' (the phone's row puts the active ones first).
import { quickChips } from '../../filters.js'
import { SparkleIcon } from '../icons.jsx'

export default function QuickChips({ filters, personalized, onChange, which = 'all' }) {
  const chips = quickChips(personalized).filter((chip) => which === 'all' || chip.on(filters) === (which === 'on'))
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
