// The map's helpers (components/PlaceMap.jsx, pages/Map.jsx): only events with real
// coordinates get a pin, events at one place share it, and the When filter keeps an
// event that is on during the window, multi-day ones included.
import { describe, expect, it } from 'vitest'
import { groupByPlace, hasCoordinates } from './components/PlaceMap.jsx'
import { onDuring } from './pages/Map.jsx'

const at = (id, lat, lng, extra = {}) => ({ id, title: `Event ${id}`, location_lat: lat, location_lng: lng, ...extra })

describe('pins', () => {
  it('only events with both coordinates are placed', () => {
    expect(hasCoordinates(at(1, 42.37, -71.11))).toBe(true)
    expect(hasCoordinates(at(2, null, null))).toBe(false)
    expect(hasCoordinates(at(3, 42.37, undefined))).toBe(false)
    expect(hasCoordinates({ id: 4 })).toBe(false)
  })

  it('events at one place share a pin, in the order first seen', () => {
    const places = groupByPlace([
      at(1, 42.376412, -71.116601),
      at(2, 42.3734, -71.1166),
      at(3, 42.3764121, -71.1166009), // same building, a rounding apart
      at(4, null, null),
    ])
    expect(places.map((p) => p.events.map((e) => e.id))).toEqual([[1, 3], [2]])
  })
})

describe('the When filter', () => {
  const now = new Date(2026, 10, 11, 9) // Wed 11 Nov 2026, 9:00 local
  const on = (y, m, d, h = 18) => new Date(y, m, d, h).toISOString()
  const events = [
    { id: 'tonight', start_time: on(2026, 10, 11) },
    { id: 'saturday', start_time: on(2026, 10, 14) },
    { id: 'next month', start_time: on(2026, 11, 2) },
    // An exhibition that opened last week and runs to the end of the month.
    { id: 'exhibition', start_time: on(2026, 10, 2, 10), end_time: on(2026, 10, 30, 17) },
  ]
  const ids = (days) => onDuring(events, days, now).map((e) => e.id)

  it('today', () => expect(ids(1)).toEqual(['tonight', 'exhibition']))
  it('this week', () => expect(ids(7)).toEqual(['tonight', 'saturday', 'exhibition']))
  it('all', () => expect(ids(null)).toEqual(['tonight', 'saturday', 'next month', 'exhibition']))
})
