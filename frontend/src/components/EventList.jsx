// A grid of event tiles: in the order given, or (`byDate`) one section per day under a
// sticky date header, "Happening now" first (format.js groupByDay), or (`byTier`) one
// section per match tier, Top picks first (filters.js groupByTier). Catalog shows its Date
// sort with byDate and its For you sort, already ordered (filters.js forYouOrder), by
// tier once the user has tiers, else as one flat grid. Switching between them is a view
// transition, so each tile glides to its place in the new layout and the headers fade in
// (motion.js, styles.css).
//
// Each tile reports what was seen on `surface` (Catalog's 'catalog') at its position in
// the list as shown: in the Date view that is the grouped order, the order the user saw.
import { useRef } from 'react'
import EventTile from './EventTile.jsx'
import { groupByDay } from '../format.js'
import { groupByTier } from '../filters.js'
import { useNearViewport } from '../motion.js'

/** `showMatch`: tiles carry their match badge (the user has tiers). */
export default function EventList({ events, byDate, byTier = false, activeId, onChange, surface = 'catalog', showMatch = false }) {
  const kind = byDate ? 'day' : byTier ? 'tier' : null
  const groups = byDate ? groupByDay(events) : byTier ? groupByTier(events) : null
  const shown = groups ? groups.flatMap((group) => group.events) : events
  // The tile's place in the list as shown, sent with its implicit signals so the
  // recommender can correct for position bias.
  const positions = new Map(shown.map((e, i) => [e.id, i]))
  const tile = (event) => (
    <EventTile
      key={event.id}
      event={event}
      active={activeId === event.id}
      onChange={(next) => onChange(event.id, next)}
      surface={surface}
      position={positions.get(event.id)}
      showMatch={showMatch}
    />
  )

  // Both views are one flat grid, the day headers spanning a full row. So switching views
  // only reorders the tiles: React keeps every one mounted (no image reloads), and each
  // glides from its old place to its new one. The wrapper's fade-in (styles.css
  // .event-list) plays once when the events arrive, not on every switch.
  const items = groups
    ? groups.flatMap((group) => [<DayHeader key={`${kind}-${group.key}`} kind={kind} group={group} />, ...group.events.map(tile)])
    : events.map(tile)
  return (
    <div className="event-list">
      <div className="grid">{items}</div>
    </div>
  )
}

/** A section's sticky header: a day's (id day-<key>, where Jump to day lands) or a tier's. */
function DayHeader({ kind, group }) {
  const ref = useRef(null)
  const near = useNearViewport(ref) // named only near the screen, like tiles (motion.js)
  const name = `${kind}-${group.key}`
  return (
    <header ref={ref} id={name} className="day-header" style={near ? { viewTransitionName: name } : undefined}>
      <h2>{group.title}</h2>
      {group.subtitle && <span className="day-subtitle">{group.subtitle}</span>}
      <span className="day-count">
        {group.events.length} {group.events.length === 1 ? 'event' : 'events'}
      </span>
    </header>
  )
}
