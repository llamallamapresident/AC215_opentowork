// Multi-day events (exhibitions, festivals, conferences) are not tiles on Discover: a
// months-long exhibition would otherwise sit at the top of every day. Instead this small
// button opens a brief, scrollable list of them, above the list (all of them) and on each
// day's header in the By date view (those running that day). Choosing one opens it in the
// panel, like a tile; the full view is the Multi-day page (/multi-day).
import { Link, useLocation } from 'react-router-dom'
import Dropdown from './Dropdown.jsx'
import { StatusIcon } from './EventTile.jsx'
import { ChevronIcon, HeartIcon, SpanIcon } from './icons.jsx'
import { formatRange, splitByRunning } from '../format.js'

/**
 * `events` are the multi-day events to list. With `grouped`, they are split into
 * Happening now and Coming up; otherwise listed as given. `compact` is the day header's
 * smaller button.
 */
export default function MultiDayMenu({ events, grouped = false, compact = false, align = 'left' }) {
  const location = useLocation()
  if (events.length === 0) return null

  const linkTo = (event) => {
    const params = new URLSearchParams(location.search)
    params.set('event', event.id)
    return { search: `?${params}` }
  }

  const sections = grouped
    ? (({ running, upcoming }) => [
        ['Happening now', running],
        ['Coming up', upcoming],
      ])(splitByRunning(events))
    : [[null, events]]

  const label = (
    <>
      <SpanIcon size={compact ? 14 : 16} />
      {compact ? `${events.length} multi-day` : `Multi-day · ${events.length}`}
      <ChevronIcon />
    </>
  )

  return (
    <Dropdown
      label={label}
      ariaLabel={`${events.length} multi-day ${events.length === 1 ? 'event' : 'events'}`}
      buttonClassName={`btn btn-small multiday-button${compact ? ' multiday-compact' : ''}`}
      align={align}
      menuClassName="multiday-menu"
    >
      {(close) => (
        <>
          <div className="multiday-scroll">
            {sections
              .filter(([, list]) => list.length > 0)
              .map(([title, list]) => (
                <section key={title ?? 'all'}>
                  {title && <h4 className="menu-heading">{title}</h4>}
                  <ul>
                    {list.map((event) => (
                      <li key={event.id}>
                        <Link to={linkTo(event)} className="multiday-item" onClick={close} viewTransition>
                          <span className="multiday-title">{event.title}</span>
                          <span className="multiday-when">
                            {formatRange(event)}
                            {event.location_name && ` · ${event.location_name}`}
                          </span>
                          <span className="multiday-marks">
                            {event.liked && <HeartIcon size={12} filled />}
                            <StatusIcon status={event.rsvp_status} />
                          </span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
          </div>
          <Link to="/multi-day" className="menu-footer" onClick={close} viewTransition>
            See all multi-day events →
          </Link>
        </>
      )}
    </Dropdown>
  )
}
