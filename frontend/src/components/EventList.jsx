// The tiles on Discover and My list: one grid in the page's own order, or, with
// ?sort=date, one section per day under a date header (format.js groupByDay). Switching
// between the two is a view transition, so each tile glides to its place in the new
// layout and the day headers fade in (motion.js, styles.css). On Discover, each day's
// header also has a menu of the multi-day events running that day (MultiDayMenu), since
// those are not tiles there.
import { useRef } from 'react'
import { useSearchParams } from 'react-router-dom'
import EventTile from './EventTile.jsx'
import MultiDayMenu from './MultiDayMenu.jsx'
import { groupByDay, runsOn } from '../format.js'
import { useNearViewport } from '../motion.js'

/** [byDate, setByDate], kept in the URL as ?sort=date so Back and shared links keep it. */
export function useByDate() {
  const [params, setParams] = useSearchParams()
  const byDate = params.get('sort') === 'date'
  // `animate: false` switches instantly, for a jump to a day that scrolls right after.
  function setByDate(on, { animate = true } = {}) {
    setParams(
      (next) => {
        if (on) next.set('sort', 'date')
        else next.delete('sort')
        return next
      },
      { replace: true, viewTransition: animate },
    )
  }
  return [byDate, setByDate]
}

/** Two-way switch between the page's own order and the by-day view. */
export function SortToggle({ byDate, onChange, defaultLabel }) {
  return (
    <div className="sort-toggle" role="radiogroup" aria-label="Order" style={{ viewTransitionName: 'sort-toggle' }}>
      <button type="button" role="radio" aria-checked={!byDate} className={!byDate ? 'on' : ''} onClick={() => onChange(false)}>
        {defaultLabel}
      </button>
      <button type="button" role="radio" aria-checked={byDate} className={byDate ? 'on' : ''} onClick={() => onChange(true)}>
        By date
      </button>
    </div>
  )
}

/** `multiDay`: multi-day events to offer on each day's header, in the By date view. */
export default function EventList({ events, byDate, mode, activeId, onChange, multiDay = [], surface }) {
  // The tile's rank in the page's own order, sent with its implicit signals so the
  // recommender can correct for position bias. Stable across the By date regrouping.
  const positions = new Map(events.map((e, i) => [e.id, i]))
  const tile = (event) => (
    <EventTile
      key={event.id}
      event={event}
      mode={mode}
      active={activeId === event.id}
      onChange={(next) => onChange(event.id, next)}
      surface={surface ?? (mode === 'mine' ? 'list' : 'discover')}
      position={positions.get(event.id)}
    />
  )

  // Both views are one flat grid, the day headers spanning a full row. So switching views
  // only reorders the tiles: React keeps every one mounted (no image reloads), and each
  // glides from its old place to its new one. The wrapper's fade-in (styles.css
  // .event-list) plays once when the events arrive, not on every switch.
  const items = byDate
    ? groupByDay(events).flatMap((group) => [
        <DayHeader key={`day-${group.key}`} group={group} multiDay={multiDay.filter((e) => runsOn(e, group.day))} />,
        ...group.events.map(tile),
      ])
    : events.map(tile)
  return (
    <div className="event-list">
      <div className="grid">{items}</div>
    </div>
  )
}

function DayHeader({ group, multiDay }) {
  const ref = useRef(null)
  const near = useNearViewport(ref) // named only near the screen, like tiles (motion.js)
  return (
    // The id is what "Jump to day" scrolls to (Discover).
    <header
      ref={ref}
      id={`day-${group.key}`}
      className="day-header"
      style={near ? { viewTransitionName: `day-${group.key}` } : undefined}
    >
      <h2>{group.title}</h2>
      {group.subtitle && <span className="day-subtitle">{group.subtitle}</span>}
      <span className="day-count">
        {group.events.length} {group.events.length === 1 ? 'event' : 'events'}
      </span>
      <MultiDayMenu events={multiDay} compact align="right" />
    </header>
  )
}
