// The map's helpers (components/PlaceMap.jsx, filters.js, components/catalog/CatalogMap):
// only events with real coordinates get a pin, events at one place share it, the first
// view frames campus, a pin's color and popup, the note about what is not on the map, and
// the date window keeps an event that is on during it, multi-day ones included; the
// event panel's map is a picture, with nothing to Tab to.
import { afterEach, describe, expect, it } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import PlaceMap, { HARVARD_YARD, campusFrame, clusterPlaces, distanceKm, groupByPlace, hasCoordinates, pinLook, placeAgenda } from './components/PlaceMap.jsx'
import { unplacedText } from './components/catalog/CatalogMap.jsx'
import { onDuring } from './filters.js'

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

  it('takes one color from its events, or rings a mix with each share, largest first', () => {
    expect(pinLook([at(1, 0, 0, { category: 'arts' }), at(2, 0, 0, { category: 'arts' })])).toEqual({ category: 'arts', shares: [['arts', 2]] })
    expect(pinLook([at(1, 0, 0, { category: 'nonsense' })]).category).toBe('other')
    const mixed = pinLook([at(1, 0, 0, { category: 'arts' }), at(2, 0, 0, { category: 'career' }), at(3, 0, 0, { category: 'career' })])
    expect(mixed).toEqual({ category: 'mixed', shares: [['career', 2], ['arts', 1]] })
  })

  it("lists a place's next five events, soonest first, and how many more", () => {
    const events = [7, 3, 5, 1, 6, 2, 4].map((d) => at(d, 0, 0, { start_time: new Date(2026, 10, 18 + d, 18).toISOString() }))
    const { shown, more, all } = placeAgenda(events)
    expect(shown.map((e) => e.id)).toEqual([1, 2, 3, 4, 5])
    expect(more).toBe(2)
    expect(all).toHaveLength(7)
    expect(placeAgenda(events.slice(0, 3)).more).toBe(0)
  })
})

describe('places that would overlap', () => {
  // Pixel positions straight from the coordinates, so the test reads like a screen.
  const place = (key, x, y, n = 1) => ({ key, lat: y, lng: x, events: Array.from({ length: n }, (_, i) => at(`${key}${i}`, y, x)) })
  const toPoint = (p) => ({ x: p.lng, y: p.lat })

  it('share one pin, anchored on the busiest, keyed by their places', () => {
    const groups = clusterPlaces([place('film', 110, 100, 10), place('art', 100, 100, 11), place('far', 300, 100)], toPoint, 30)
    expect(groups.map((g) => g.key)).toEqual(['art|film', 'far'])
    expect(groups[0].places.map((p) => p.key)).toEqual(['art', 'film'])
    expect(groups[0].events).toHaveLength(21)
    // The pin sits at the events' mean position.
    expect(groups[0].lng).toBeCloseTo((100 * 11 + 110 * 10) / 21)
  })

  it('a lone place keeps its own key and position', () => {
    const [only] = clusterPlaces([place('yard', 42.3744, -71.1169, 2)], () => ({ x: 0, y: 0 }))
    expect(only).toMatchObject({ key: 'yard', lat: -71.1169, lng: 42.3744 })
  })

  it('places far enough apart keep their own pins', () => {
    expect(clusterPlaces([place('a', 0, 0), place('b', 30, 0), place('c', 0, 31)], toPoint, 30)).toHaveLength(3)
  })

  it('joins a group by distance to its busiest place, not to the last one added', () => {
    // b is 20px from a, c 20px from b but 40px from a: c starts its own pin.
    const groups = clusterPlaces([place('a', 0, 0, 3), place('b', 20, 0, 2), place('c', 40, 0)], toPoint, 30)
    expect(groups.map((g) => g.key)).toEqual(['a|b', 'c'])
  })
})

describe('the first view', () => {
  const place = (key, lat, lng, n = 1) => ({ key, lat, lng, events: Array.from({ length: n }, (_, i) => at(`${key}${i}`, lat, lng)) })
  const campus = [place('yard', 42.3744, -71.1169), place('science', 42.377, -71.1167, 3), place('seas', 42.3633, -71.126, 2)]
  const far = [place('concord', 42.4604, -71.3489, 2), place('mit', 42.3601, -71.0942)]

  it('measures distance in kilometres', () => {
    expect(distanceKm(HARVARD_YARD, HARVARD_YARD)).toBe(0)
    const mit = distanceKm(HARVARD_YARD, [42.3601, -71.0942])
    expect(mit).toBeGreaterThan(2.2)
    expect(mit).toBeLessThan(2.6)
  })

  it('frames the places within 2 km of Harvard Yard, counting the events left out', () => {
    const frame = campusFrame([...campus, ...far])
    expect(frame.campus).toBe(true)
    expect(frame.places.map((p) => p.key)).toEqual(['yard', 'science', 'seas'])
    expect(frame.outside).toBe(3)
  })

  it('frames everything when campus has fewer than three places, or nothing is far', () => {
    expect(campusFrame([campus[0], campus[1], ...far])).toMatchObject({ campus: false, outside: 0 })
    expect(campusFrame([campus[0], campus[1], ...far]).places).toHaveLength(4)
    expect(campusFrame(campus)).toMatchObject({ campus: false, outside: 0 })
  })
})

describe('what is not on the map', () => {
  it('says how many are online and how many have no place', () => {
    expect(unplacedText(12, 9)).toBe("12 online and 9 without a location aren't on the map")
    expect(unplacedText(1, 0)).toBe("1 online event isn't on the map")
    expect(unplacedText(4, 0)).toBe("4 online events aren't on the map")
    expect(unplacedText(0, 1)).toBe("1 event without a location isn't on the map")
    expect(unplacedText(0, 3)).toBe("3 events without a location aren't on the map")
  })

  it('says it in one line on phones', () => {
    expect(unplacedText(12, 9, true)).toBe("21 events aren't on the map")
    expect(unplacedText(4, 0, true)).toBe("4 online events aren't on the map")
  })
})

describe('onDuring', () => {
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

describe('the event panel map', () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  // jsdom has no ResizeObserver; the map only uses it to measure itself again.
  globalThis.ResizeObserver ??= class {
    observe() {}
    disconnect() {}
  }
  let root = null
  let box = null
  afterEach(async () => {
    await act(async () => root?.unmount())
    box?.remove()
    root = null
  })
  async function mount(props) {
    box = document.createElement('div')
    document.body.appendChild(box)
    root = createRoot(box)
    await act(async () => root.render(h(PlaceMap, props)))
    return box
  }
  const event = at(7, 42.3744, -71.1169, { location_name: 'Sever Hall', start_time: '2026-11-20T18:00:00-05:00' })
  const tabStops = (el) => [...el.querySelectorAll('a[href], button, [tabindex]')].filter((n) => n.tabIndex >= 0)

  it('is a picture of the place with no Tab stops and no zoom buttons', async () => {
    const el = await mount({ events: [event] })
    const map = el.querySelector('.place-map')
    expect(map.getAttribute('role')).toBe('img')
    expect(map.getAttribute('aria-label')).toBe('Map of Sever Hall')
    expect(map.tabIndex).toBe(-1)
    expect(el.querySelector('.leaflet-control-zoom')).toBeNull()
    expect(el.querySelector('.leaflet-marker-icon')).not.toBeNull()
    expect(tabStops(el)).toEqual([])
  })

  it('stays a control when there is something to pick', async () => {
    const el = await mount({ events: [event], onPick: () => {} })
    expect(el.querySelector('.place-map').getAttribute('role')).toBe('region')
    expect(el.querySelector('.leaflet-control-zoom')).not.toBeNull()
    expect(tabStops(el).length).toBeGreaterThan(0)
  })
})
