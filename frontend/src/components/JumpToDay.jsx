// A month calendar for picking one day, Sunday first. Each day with events shows how many
// under its date (with the page's other filters applied; filters.js eventsPerDay, the
// rule the date presets and the list use, so an exhibition counts on each day it is open)
// and can be picked; the rest are dimmed. Catalog's When menu and its filter sheet use it: picking a day narrows the
// list and the map to that day (?when=2026-11-21).
//
//   <MonthCalendar counts={Map('2026-11-21' -> 4)} selected="2026-11-21" onPick={key => …} />
//
// It opens on the selected day's month, else this one, and pages between this month and
// the last month with events.
import { useState } from 'react'
import { ChevronIcon } from './icons.jsx'
import { dayKey, monthGrid } from '../format.js'

const WEEKDAYS = Array.from({ length: 7 }, (_, i) =>
  new Date(2026, 0, 4 + i).toLocaleDateString(undefined, { weekday: 'narrow' }), // Jan 4 2026 is a Sunday
)

const monthsFrom = (from, to) => (to.getFullYear() - from.getFullYear()) * 12 + to.getMonth() - from.getMonth()
const dateOf = (key) => new Date(`${key}T12:00:00`)

export default function MonthCalendar({ counts, onPick, selected = null }) {
  const today = new Date()
  const todayKey = dayKey(today)
  const keys = [...counts.keys()].sort()
  const last = keys.length ? dateOf(keys[keys.length - 1]) : today
  // Months are numbered from now: 0 is this month. Never before this month or after the
  // last month with events (or the picked day's month).
  const maxOffset = Math.max(monthsFrom(today, last), selected ? monthsFrom(today, dateOf(selected)) : 0)
  const [offset, setOffset] = useState(() => (selected ? Math.max(0, Math.min(maxOffset, monthsFrom(today, dateOf(selected)))) : 0))
  const shown = new Date(today.getFullYear(), today.getMonth() + offset, 1)
  const weeks = monthGrid(shown.getFullYear(), shown.getMonth())
  const title = shown.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })

  return (
    <div className="month">
      <div className="month-head">
        <button type="button" className="icon-btn" aria-label="Previous month" disabled={offset <= 0} onClick={() => setOffset((o) => o - 1)}>
          <span className="flip">
            <ChevronIcon />
          </span>
        </button>
        {/* Keyed, so the month name fades as it changes. */}
        <strong key={title} className="month-title" aria-live="polite">
          {title}
        </strong>
        <button type="button" className="icon-btn" aria-label="Next month" disabled={offset >= maxOffset} onClick={() => setOffset((o) => o + 1)}>
          <span className="flip-next">
            <ChevronIcon />
          </span>
        </button>
      </div>

      <div className="month-grid" role="group" aria-label={title} key={`grid-${title}`}>
        {WEEKDAYS.map((d, i) => (
          <span key={`wd-${i}`} className="weekday" aria-hidden="true">
            {d}
          </span>
        ))}
        {weeks.flat().map((date, i) => {
          if (!date) return <span key={`blank-${i}`} />
          const key = dayKey(date)
          const count = counts.get(key) ?? 0
          const label = date.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })
          const isSelected = key === selected
          return (
            <button
              key={key}
              type="button"
              className={`day${count ? ' day-has' : ''}${key === todayKey ? ' day-today' : ''}${isSelected ? ' cat-day-selected' : ''}`}
              disabled={!count && !isSelected}
              aria-pressed={isSelected}
              aria-label={count ? `${label}, ${count} ${count === 1 ? 'event' : 'events'}` : `${label}, no events`}
              title={count ? `${count} ${count === 1 ? 'event' : 'events'}` : undefined}
              onClick={() => onPick(key)}
            >
              <span className="day-number">{date.getDate()}</span>
              {count > 0 && <span className="day-count-badge">{count}</span>}
            </button>
          )
        })}
      </div>

      <div className="month-foot">
        <button type="button" className="link-button" disabled={!counts.get(todayKey)} onClick={() => onPick(todayKey)}>
          Today
        </button>
        <span className="muted">Numbers: events on that day</span>
      </div>
    </div>
  )
}
