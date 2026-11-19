// "Ongoing & multi-day (N)": exhibitions, festivals and conferences that run for days,
// collapsed into one strip above Catalog's list, so a months-long exhibition does not sit
// at the top of every day. It holds the multi-day events that pass the filters and touch
// the date window. Open, it lists them as small cards: those already running first (the
// soonest to end first), then those still to come. A card opens the event's panel.
// It starts open when nothing else matches, so the page never says "no events" over
// events it is hiding. On the map they are ordinary pins.
import { useId, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ChevronIcon, CheckIcon, HeartIcon, SpanIcon, StarIcon } from '../icons.jsx'
import { DECISION_LABELS, categoryLabel, decisionState, eventPlace, formatRange, splitByRunning } from '../../format.js'

const MARKS = {
  going: { Icon: CheckIcon, className: 'state-pill-going' },
  interested: { Icon: StarIcon, className: 'state-pill-interested' },
  liked: { Icon: HeartIcon, className: 'state-pill-liked' },
}

export default function MultiDayStrip({ events, startOpen = false }) {
  const id = useId()
  const location = useLocation()
  const [choice, setChoice] = useState(null) // the user's own open/closed, once they choose
  const open = choice ?? startOpen
  if (events.length === 0) return null

  const { running, upcoming } = splitByRunning(events)
  const linkTo = (event) => {
    const params = new URLSearchParams(location.search)
    params.set('event', event.id)
    return { search: `?${params}` }
  }

  return (
    <section className={`cat-strip${open ? ' cat-strip-open' : ''}`}>
      <button type="button" className="cat-strip-head" aria-expanded={open} aria-controls={id} onClick={() => setChoice(!open)}>
        <SpanIcon size={16} />
        <span className="cat-strip-name">Ongoing &amp; multi-day</span>
        <span className="cat-count">{events.length}</span>
        <span className="cat-strip-chevron">
          <ChevronIcon />
        </span>
      </button>
      {open && (
        <ul id={id} className="cat-strip-list">
          {[...running, ...upcoming].map((event) => {
            const state = decisionState(event)
            const mark = MARKS[state]
            const place = eventPlace(event)
            return (
              <li key={event.id}>
                <Link to={linkTo(event)} className={`cat-strip-item cat-strip-${event.category ?? 'other'}`} viewTransition>
                  <span className="cat-strip-when">
                    {formatRange(event)}
                    {mark && (
                      <span className={`state-pill ${mark.className}`}>
                        <mark.Icon size={11} filled={state === 'liked'} />
                        {DECISION_LABELS[state].state}
                      </span>
                    )}
                  </span>
                  <span className="cat-strip-title">{event.title}</span>
                  <span className="cat-strip-where">
                    {categoryLabel(event.category ?? 'other')}
                    {place?.name && ` · ${place.name}`}
                  </span>
                </Link>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
