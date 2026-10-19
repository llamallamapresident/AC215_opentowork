// "Jump to a day": a button that opens a month calendar. Each day with events shows how
// many (after the current search and filters) under its date and can be picked; the rest
// are dimmed. Picking one hands
// its key ('2026-10-24') to `onJump`; Discover then shows By date and scrolls to it.
import { useMemo, useState } from 'react'
import Dropdown from './Dropdown.jsx'
import { CalendarIcon, ChevronIcon } from './icons.jsx'
import { dayKey, groupByDay, monthGrid } from '../format.js'

const WEEKDAYS = Array.from({ length: 7 }, (_, i) =>
  new Date(2026, 0, 4 + i).toLocaleDateString(undefined, { weekday: 'narrow' }), // Jan 4 2026 is a Sunday
)

/** `events` are the tiles Discover shows (filtered, no multi-day). */
export default function JumpToDay({ events, onJump }) {
  // How many events each day has, by day key. "Happening now" counts toward today.
  const counts = useMemo(() => {
    const today = dayKey(new Date())
    const map = new Map()
    for (const group of groupByDay(events)) {
      const key = group.key === 'now' ? today : group.key
      map.set(key, (map.get(key) ?? 0) + group.events.length)
    }
    return map
  }, [events])

  const label = (
    <>
      <CalendarIcon />
      Jump to day
      <ChevronIcon />
    </>
  )

  return (
    <Dropdown label={label} ariaLabel="Jump to a day" buttonClassName="btn btn-small toolbar-button" align="right" menuClassName="calendar-menu">
      {(close) => (
        <MonthCalendar
          counts={counts}
          onPick={(key) => {
            close()
            onJump(key)
          }}
        />
      )}
    </Dropdown>
  )
}

function MonthCalendar({ counts, onPick }) {
  const today = new Date()
  const todayKey = dayKey(today)
  const keys = [...counts.keys()].sort()
  const last = keys.length ? new Date(`${keys[keys.length - 1]}T12:00:00`) : today
  // Months are numbered from now: 0 is this month. Never before this month or after the
  // last month with events.
  const [offset, setOffset] = useState(0)
  const maxOffset = (last.getFullYear() - today.getFullYear()) * 12 + last.getMonth() - today.getMonth()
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

      <div className="month-grid" role="grid" aria-label={title} key={`grid-${title}`}>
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
          return (
            <button
              key={key}
              type="button"
              className={`day${count ? ' day-has' : ''}${key === todayKey ? ' day-today' : ''}`}
              disabled={!count}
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
        <button type="button" className="link-button" disabled={!keys.length} onClick={() => onPick(todayKey)}>
          Today
        </button>
        <span className="muted">Numbers: events that day, with your filters.</span>
      </div>
    </div>
  )
}
