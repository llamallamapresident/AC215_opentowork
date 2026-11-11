// Map: upcoming events on a map of campus, one pin per place. A pin's popup lists the
// events there; picking one opens the usual event panel beside the map (?event=<id>).
//
// "When" narrows the pins to today, the next 7 days, or everything upcoming. Only
// events whose place the extractor could locate are pinned (extractor/geocode.py);
// the count under the heading says how many are not, and the Catalog still lists them.
// Online events have no pin.
import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import api from '../api.js'
import { useEventList } from '../useEventList.js'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import PlaceMap, { hasCoordinates } from '../components/PlaceMap.jsx'
import { eventSpan, startOfDay } from '../format.js'

const WHEN = [
  { key: 'today', label: 'Today', days: 1 },
  { key: 'week', label: 'This week', days: 7 },
  { key: 'all', label: 'All', days: null },
]

/** Events on during [today, today + days), multi-day ones included while they last. */
export function onDuring(events, days, now = new Date()) {
  if (days == null) return events
  const from = startOfDay(now)
  const to = new Date(from)
  to.setDate(to.getDate() + days)
  return events.filter((event) => {
    const span = eventSpan(event)
    return span.start < to && span.last >= from
  })
}

export default function MapPage() {
  const { events, error, replaceEvent } = useEventList('feed', () => api.getFeed().then((page) => page.events))
  const [params, setParams] = useSearchParams()
  const when = WHEN.find((w) => w.key === params.get('when')) ?? WHEN[1]
  const panel = useOpenEvent(events)

  const [shown, unplaced] = useMemo(() => {
    const on = onDuring(events ?? [], when.days)
    return [on.filter(hasCoordinates), on.filter((e) => !hasCoordinates(e)).length]
  }, [events, when])

  function setWhen(key) {
    setParams((next) => {
      if (key === 'week') next.delete('when')
      else next.set('when', key)
      return next
    }, { replace: true })
  }

  function open(id) {
    setParams((next) => {
      next.set('event', id)
      return next
    }, { viewTransition: true })
  }

  return (
    <>
      <div className="page-head">
        <div style={{ viewTransitionName: 'page-title-map', viewTransitionClass: 'page-title' }}>
          <h1>Map</h1>
          <p className="subtitle">
            {events
              ? `${shown.length} event${shown.length === 1 ? '' : 's'} on the map` +
                (unplaced ? ` · ${unplaced} without a known place (see Catalog)` : '')
              : 'Where things are happening.'}
          </p>
        </div>
        <div className="when-toggle" role="radiogroup" aria-label="When">
          {WHEN.map((w) => (
            <button key={w.key} type="button" role="radio" aria-checked={w.key === when.key}
              className={w.key === when.key ? 'on' : ''} onClick={() => setWhen(w.key)}>
              {w.label}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="error fade-in">Could not load events: {error}</p>}
      {!events && !error && <p className="muted loading">Loading…</p>}

      <div className={`split${panel.isOpen && events ? ' split-open' : ''}`}>
        <div className="split-list">
          {events && <PlaceMap events={shown} onPick={open} className="place-map-page" />}
        </div>
        {panel.isOpen && events && (
          <EventPanel event={panel.event} onClose={panel.close} onChange={(next) => replaceEvent(panel.event.id, next)} />
        )}
      </div>
    </>
  )
}
