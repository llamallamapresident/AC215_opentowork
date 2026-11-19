// Maps of event places, drawn with Leaflet on OpenStreetMap tiles (no API key).
//
// The extractor adds coordinates to an event's place when it can find them with
// confidence (extractor/geocode.py): location_lat / location_lng. Events without
// them are never guessed onto the map; the panel keeps its Google Maps link for those.
//
//   <PlaceMap events={[event]} />                                     one pin, in the event panel
//   <PlaceMap events={events} onPick={open} gestures="greedy"
//             frame="campus" fitKey={filtersKey} controlRef={ref}
//             fitPadding={{ bottom: 120 }} />                          Catalog's map view
//
// A map with nothing to pick (no `onPick`: the event panel's) is a picture of the place,
// not a control (`interactive` false unless asked): no zoom buttons, no dragging or
// zooming, no keyboard, and no Tab stops, so the keyboard goes from the place's link
// above it straight on to the panel's decisions. The link already opens a full map.
//
// Events at the same coordinates share one pin, colored by their category (a mix of
// categories gets a neutral pin ringed with theirs) and showing how many; its popup lists
// the place's next five events, soonest first, with the rest a tap away. Places whose pins
// would overlap at the map's zoom share one too, with a halo (clusterPlaces): a tap zooms
// in until they come apart, or lists all their events when they never will.
//
// Gestures. `cooperative` (the default) leaves the wheel and a trackpad pinch to the
// page, as maps embedded in pages do. `greedy` (Catalog's full-height map, which never scrolls the page) is Google Maps'
// way: the wheel zooms around the pointer while it is over the map, in quarter levels;
// a trackpad pinch (ctrl+wheel in Chromium and Firefox, gesture events in Safari) zooms
// in step with the fingers; a touch pinch zooms as Leaflet does.
//
// The view is fitted when the map first has pins and whenever `fitKey` changes (Catalog
// passes its filters), keeping `fitPadding` px clear on each side (36 by default; Catalog
// keeps its notes' corner free), never when only a decision changes an event, so a heart or an RSVP
// made from a popup keeps the user's pan, zoom and open popup. With `frame="campus"` the
// first fit frames the pins within 2 km of Harvard Yard when there are at least three
// (a few far-off places would otherwise shrink campus to a corner); `controlRef.current`
// then offers fitAll(). `onView({ outside, zoomedIn, popup })` reports, after every move,
// how many events a campus frame leaves out of view (0 once everything was fitted),
// whether the user zoomed in past the fit, and whether a popup is open.
import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import '../styles/map.css'
import { categoryLabel, whenShort } from '../format.js'
import { artTileHtml } from '../art.js'

export const HARVARD_YARD = [42.3744, -71.1169]
const TILES = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
const CAMPUS_KM = 2
const POPUP_SHOWN = 5
// Zoom levels per pixel of a trackpad pinch's deltaY (ctrl+wheel): a notch of a mouse
// wheel with Ctrl held (100px) is one level, a pinch follows the fingers.
const PINCH_RATE = 0.01
const ZOOM_SNAP = 0.25

/** True when the event's place has coordinates the map can use. */
export function hasCoordinates(event) {
  return Number.isFinite(event?.location_lat) && Number.isFinite(event?.location_lng)
}

/** Events grouped by place: [{ key, lat, lng, events }], in the order first seen. */
export function groupByPlace(events) {
  const groups = new Map()
  for (const event of events) {
    if (!hasCoordinates(event)) continue
    const key = `${event.location_lat.toFixed(5)},${event.location_lng.toFixed(5)}`
    if (!groups.has(key)) groups.set(key, { key, lat: event.location_lat, lng: event.location_lng, events: [] })
    groups.get(key).events.push(event)
  }
  return [...groups.values()]
}

// Pins whose centres would sit closer than this on screen share one pin. At the campus
// frame the buildings around the Yard are a few pixels apart, and a pin drawn under
// another can be neither seen nor tapped. A finger needs more: each pin answers taps on a
// 44px disc (styles/map.css), so on a touch screen pins keep that far apart, and no
// pin's invisible disc lies over a neighbour's face.
export const CLUSTER_PX = 30
export const TOUCH_CLUSTER_PX = 44
const clusterRadius = () => (window.matchMedia?.('(pointer: coarse)').matches ? TOUCH_CLUSTER_PX : CLUSTER_PX)

/**
 * Places that would overlap on screen, merged: [{ key, lat, lng, places, events }].
 * `toPoint(place)` -> { x, y }, its pixel position at the map's zoom. Greedy, the busiest
 * place first: each place joins the first group whose busiest place is within `radius`
 * pixels, else starts one. A group's pin sits at its events' mean position; its key is
 * its places' keys, sorted, so the same group keeps its pin from one render to the next
 * (a lone place keeps its own key).
 */
export function clusterPlaces(places, toPoint, radius = CLUSTER_PX) {
  const order = [...places].sort((a, b) => b.events.length - a.events.length || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))
  const groups = []
  for (const place of order) {
    const { x, y } = toPoint(place)
    const near = groups.find((group) => Math.hypot(group.x - x, group.y - y) < radius)
    if (near) near.places.push(place)
    else groups.push({ x, y, places: [place] })
  }
  return groups.map(({ places: members }) => {
    const events = members.flatMap((place) => place.events)
    const mean = (pick) => members.reduce((sum, place) => sum + pick(place) * place.events.length, 0) / events.length
    return {
      key: members.map((place) => place.key).sort().join('|'),
      lat: members.length === 1 ? members[0].lat : mean((place) => place.lat),
      lng: members.length === 1 ? members[0].lng : mean((place) => place.lng),
      places: members,
      events,
    }
  })
}

/** Kilometres between two [lat, lng] points (haversine). */
export function distanceKm([lat1, lng1], [lat2, lng2]) {
  const rad = Math.PI / 180
  const dLat = (lat2 - lat1) * rad
  const dLng = (lng2 - lng1) * rad
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLng / 2) ** 2
  return 6371 * 2 * Math.asin(Math.sqrt(a))
}

/**
 * Which places the first view frames: those within `radiusKm` of `center` when there
 * are at least `min` of them, else all. { places, campus, outside }: `outside` is how
 * many events sit at the places left out.
 */
export function campusFrame(places, { center = HARVARD_YARD, radiusKm = CAMPUS_KM, min = 3 } = {}) {
  const near = places.filter((place) => distanceKm(center, [place.lat, place.lng]) <= radiusKm)
  if (near.length < min || near.length === places.length) return { places, campus: false, outside: 0 }
  const outside = places.filter((place) => !near.includes(place)).reduce((sum, place) => sum + place.events.length, 0)
  return { places: near, campus: true, outside }
}

const CATEGORIES = ['career', 'academic', 'social', 'arts', 'wellness', 'community', 'other']
const categoryOf = (event) => (CATEGORIES.includes(event.category) ? event.category : 'other')

/** A pin's look: its events' category, or 'mixed' with each category's share, largest
 *  first: { category, shares: [[slug, count]] }. */
export function pinLook(events) {
  const counts = new Map()
  for (const event of events) counts.set(categoryOf(event), (counts.get(categoryOf(event)) ?? 0) + 1)
  const shares = [...counts].sort((a, b) => b[1] - a[1] || CATEGORIES.indexOf(a[0]) - CATEGORIES.indexOf(b[0]))
  return { category: shares.length === 1 ? shares[0][0] : 'mixed', shares }
}

/** A place's events, soonest first: { shown (the next `limit`), more (how many after) }. */
export function placeAgenda(events, limit = POPUP_SHOWN) {
  const sorted = [...events].sort((a, b) => new Date(a.start_time) - new Date(b.start_time) || a.id - b.id)
  return { shown: sorted.slice(0, limit), all: sorted, more: Math.max(0, sorted.length - limit) }
}

const escape = (text) =>
  String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

const solid = (slug) => `var(--cat-${slug}-solid)`

// The pin, drawn in CSS (styles/map.css): a dot in its category's color, or for a mix a
// neutral center ringed by each category's share. A count when it holds more than one;
// a halo when it holds several places (`group`), which a tap zooms into.
function pinIcon(events, group = false) {
  const { category, shares } = pinLook(events)
  const count = events.length
  let ring = ''
  if (category === 'mixed') {
    let at = 0
    const stops = shares.map(([slug, n]) => {
      const from = at
      at += (n / count) * 360
      return `${solid(slug)} ${from}deg ${at}deg`
    })
    ring = ` style="--pin-ring: conic-gradient(${stops.join(', ')})"`
  }
  const size = group ? 32 : count > 1 ? 28 : 18
  return L.divIcon({
    className: `map-marker map-marker-${category}${count > 1 ? ' map-marker-many' : ''}${group ? ' map-marker-group' : ''}`,
    html: `<span class="map-marker-face"${ring}>${count > 1 ? count : ''}</span>`,
    iconSize: [size, size],
  })
}

const placeName = (events) => events[0]?.location_name || 'This place'
const eventCount = (n) => `${n} ${n === 1 ? 'event' : 'events'}`

function pinTitle(group) {
  if (group.places.length > 1) return `${group.places.length} places, ${eventCount(group.events.length)}`
  return `${placeName(group.events)}: ${eventCount(group.events.length)}`
}

// The popup: the place, then its next events, each a button that opens the event: its
// art as a small square (art.js artTileHtml: the photo, else its category's colors and
// icon, as on Catalog's tiles), its time and its title; "+N more" lists the rest in
// place, in a scrolling box. For a pin of several places (`places` > 1), each event also
// says where.
function popupHtml(events, expanded, places = 1) {
  const { shown, all, more } = placeAgenda(events)
  const list = expanded ? all : shown
  const where = (event) => (places > 1 && event.location_name ? ` · ${escape(event.location_name)}` : '')
  const items = list
    .map(
      (event) =>
        `<li><button type="button" class="map-pop-event" data-event="${escape(event.id)}">` +
        artTileHtml(event, { className: 'map-pop-art', title: categoryLabel(categoryOf(event)) }) +
        `<span class="map-pop-text"><span class="map-pop-meta">${escape(whenShort(event))}${where(event)}</span>` +
        `<span class="map-pop-title">${escape(event.title)}</span></span></button></li>`,
    )
    .join('')
  const name = places > 1 ? `${places} places close together` : escape(events[0].location_name ?? '')
  return (
    `<div class="map-pop">${name ? `<p class="map-pop-place">${name}</p>` : ''}` +
    `<ul class="map-pop-list${expanded ? ' map-pop-list-all' : ''}">${items}</ul>` +
    (more > 0 && !expanded ? `<button type="button" class="map-pop-more" data-more="1">+${more} more</button>` : '') +
    '</div>'
  )
}

const signature = (events, group) => `${group ? 'g' : ''}${events.length}|${pinLook(events).shares.map(([s, n]) => `${s}${n}`).join(',')}`
const POPUP_OPTIONS = { className: 'map-pop-wrap', maxWidth: 300, minWidth: 220, autoPanPadding: [16, 16] }
const snap = (zoom) => Math.round(zoom / ZOOM_SNAP) * ZOOM_SNAP

// At a fractional zoom (the wheel zooms in quarter levels) the browser scales the tile
// pane and anti-aliases each tile's edges, which leaves hairline seams between tiles.
// Each tile is drawn a pixel larger than its slot, so neighbours overlap by a pixel and
// the seams close (the overlap itself is invisible: both sides show the same map).
const SeamlessTiles = L.TileLayer.extend({
  _initTile(tile) {
    L.TileLayer.prototype._initTile.call(this, tile)
    const size = this.getTileSize()
    tile.style.width = `${size.x + 1}px`
    tile.style.height = `${size.y + 1}px`
  },
})

/** Pinch-to-zoom from a trackpad: ctrl+wheel (Chromium, Firefox) and Safari's gesture
 *  events, zooming around the pointer. Returns the cleanup. */
function attachPinch(map, el) {
  let target = null // the zoom the fingers asked for, unsnapped, while a pinch goes on
  let point = null
  let settle = 0
  let gesture = null // Safari: { start } while a gesture sequence runs

  const clamp = (zoom) => Math.min(map.getMaxZoom(), Math.max(map.getMinZoom(), zoom))
  function zoomTo(zoom, at) {
    target = clamp(zoom)
    point = at
    const snapped = clamp(snap(target))
    if (snapped !== map.getZoom()) map.setZoomAround(point, snapped)
    // A request made during the zoom animation is dropped by Leaflet; the last one lands
    // once the fingers rest.
    clearTimeout(settle)
    settle = setTimeout(() => {
      const last = clamp(snap(target))
      if (last !== map.getZoom()) map.setZoomAround(point, last)
      target = null
    }, 180)
  }

  function onWheel(e) {
    if (!e.ctrlKey) return // a plain wheel: Leaflet's scrollWheelZoom
    // Ahead of Leaflet (capture) and instead of the browser's page zoom.
    e.preventDefault()
    e.stopPropagation()
    if (gesture) return // Safari sends gesture events for the same pinch
    zoomTo((target ?? map.getZoom()) - e.deltaY * PINCH_RATE, map.mouseEventToContainerPoint(e))
  }
  function onGestureStart(e) {
    e.preventDefault()
    gesture = { start: map.getZoom() }
  }
  function onGestureChange(e) {
    e.preventDefault()
    if (!gesture || !(e.scale > 0)) return
    zoomTo(gesture.start + Math.log2(e.scale), map.mouseEventToContainerPoint(e))
  }
  function onGestureEnd(e) {
    e.preventDefault()
    gesture = null
  }

  el.addEventListener('wheel', onWheel, { capture: true, passive: false })
  el.addEventListener('gesturestart', onGestureStart, { passive: false })
  el.addEventListener('gesturechange', onGestureChange, { passive: false })
  el.addEventListener('gestureend', onGestureEnd, { passive: false })
  return () => {
    clearTimeout(settle)
    el.removeEventListener('wheel', onWheel, { capture: true })
    el.removeEventListener('gesturestart', onGestureStart)
    el.removeEventListener('gesturechange', onGestureChange)
    el.removeEventListener('gestureend', onGestureEnd)
  }
}

export default function PlaceMap({
  events,
  onPick,
  zoom = 16,
  className = '',
  gestures = 'cooperative',
  frame = 'all',
  fitKey,
  controlRef,
  onView,
  interactive = Boolean(onPick),
  label = interactive ? 'Map of event places' : `Map of ${events[0]?.location_name || 'the event place'}`,
  fitPadding,
}) {
  const box = useRef(null)
  const map = useRef(null)
  const layer = useRef(null)
  const markers = useRef(new Map()) // pin key (a place's, or its group's) -> { marker, group, sig }
  const expanded = useRef(new Set()) // pins whose popup lists every event
  const groupList = useRef(null) // { key, popup }: the open list of a group too close to split
  const fitted = useRef(null) // the fitKey the view was last fitted for
  const fitZoom = useRef(null) // the zoom of that fit
  const campus = useRef(false) // the last fit framed campus and left places out
  const popupOpen = useRef(false)
  const all = useRef([]) // every place, for fitAll and the outside count
  const pick = useRef(onPick)
  pick.current = onPick
  const view = useRef(onView)
  view.current = onView
  const report = useRef(() => {})
  const draw = useRef(() => {})

  // One Leaflet map for the component's life.
  useEffect(() => {
    const greedy = interactive && gestures === 'greedy'
    const still = interactive ? null : { dragging: false, touchZoom: false, doubleClickZoom: false, boxZoom: false, keyboard: false }
    const m = L.map(box.current, {
      zoomControl: interactive,
      scrollWheelZoom: greedy,
      ...(greedy ? { zoomSnap: ZOOM_SNAP, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, wheelDebounceTime: 30, touchZoom: true } : null),
      ...still,
    }).setView(HARVARD_YARD, 15)
    map.current = m
    // A new map has no view of its own yet (React may mount the component twice).
    fitted.current = null
    campus.current = false
    new SeamlessTiles(TILES, { attribution: ATTRIBUTION, maxZoom: 19 }).addTo(m)
    // A picture's credits stay readable and clickable, but out of the Tab order.
    if (!interactive) {
      for (const link of box.current.querySelectorAll('.leaflet-control-attribution a')) link.tabIndex = -1
    }
    layer.current = L.layerGroup().addTo(m)
    const detach = greedy ? attachPinch(m, box.current) : null

    // How many events are outside what the map shows, for "N more outside this view",
    // and whether the user has zoomed in past the fitted view.
    report.current = () => {
      if (!view.current || !map.current) return
      const bounds = m.getBounds()
      const outside = campus.current
        ? all.current.reduce((sum, place) => sum + (bounds.contains([place.lat, place.lng]) ? 0 : place.events.length), 0)
        : 0
      view.current({ outside, zoomedIn: fitZoom.current != null && m.getZoom() > fitZoom.current + 0.01, popup: popupOpen.current })
    }
    m.on('moveend', () => report.current())
    m.on('zoomend', () => draw.current())
    m.on('popupopen', () => {
      popupOpen.current = true
      report.current()
    })
    m.on('popupclose', () => {
      popupOpen.current = false
      report.current()
    })

    // The page lays the map out after it mounts (a sheet slides, a column opens): measure
    // again once it has its final size.
    const resize = new ResizeObserver(() => m.invalidateSize())
    resize.observe(box.current)
    const tracked = markers.current
    return () => {
      resize.disconnect()
      detach?.()
      m.remove()
      map.current = null
      tracked.clear()
    }
    // The gestures are fixed for the map's life.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The pins for the map's zoom: places that would overlap share one (clusterPlaces),
  // changed in place, so a decision redraws one pin's popup without closing it or moving
  // the map. Drawn again after every zoom, when places come apart or close up.
  draw.current = () => {
    const m = map.current
    if (!m) return
    const zoomNow = m.getZoom()
    const groups = clusterPlaces(all.current, (place) => m.project([place.lat, place.lng], zoomNow), clusterRadius())
    const seen = new Set()
    for (const group of groups) {
      seen.add(group.key)
      const several = group.places.length > 1
      const sig = signature(group.events, several)
      const known = markers.current.get(group.key)
      if (known) {
        known.group = group
        known.marker.options.title = pinTitle(group)
        if (known.sig !== sig) {
          known.marker.setIcon(pinIcon(group.events, several))
          known.sig = sig
        } else known.marker.getElement()?.setAttribute('title', pinTitle(group))
        if (known.marker.isPopupOpen()) known.marker.getPopup().update()
        continue
      }
      const entry = { group, sig }
      const marker = L.marker([group.lat, group.lng], {
        icon: pinIcon(group.events, several),
        keyboard: interactive,
        interactive,
        title: pinTitle(group),
        riseOnHover: interactive,
      })
      entry.marker = marker
      if (pick.current && several) {
        // A pin of several places zooms in until they come apart (Google Maps' way);
        // places too close for that list their events together.
        const open = () => openGroup(group.key)
        marker.on('click', open)
        marker.on('keypress', (e) => e.originalEvent.keyCode === 13 && open())
      } else if (pick.current) {
        marker.bindPopup(() => popupHtml(entry.group.events, expanded.current.has(group.key)), POPUP_OPTIONS)
        // The popup's element lives as long as it is open; its content is redrawn.
        marker.on('popupopen', (e) => wirePopup(e.popup, group.key))
      }
      marker.addTo(layer.current)
      markers.current.set(group.key, entry)
    }
    for (const [key, entry] of markers.current) {
      if (seen.has(key)) continue
      layer.current.removeLayer(entry.marker)
      markers.current.delete(key)
      expanded.current.delete(key)
    }
    // A list of several places: redrawn while its group stands, closed when it splits.
    const list = groupList.current
    if (list && m.hasLayer(list.popup)) {
      if (seen.has(list.key)) list.popup.update()
      else m.closePopup(list.popup)
    }
  }

  // A popup's clicks: an event opens it; "+N more" lists the rest in place. Its photos
  // show once loaded and go if they fail (load and error do not bubble: caught on the way down).
  function wirePopup(popup, key) {
    const el = popup.getElement()
    if (!el.dataset.artWired) {
      el.dataset.artWired = '1'
      el.addEventListener('load', (e) => e.target.matches?.('.art-photo') && e.target.parentElement.classList.add('art-photo-in'), true)
      el.addEventListener('error', (e) => e.target.matches?.('.art-photo') && e.target.remove(), true)
    }
    el.onclick = (click) => {
      const target = click.target.closest('button')
      if (target?.dataset.event) pick.current?.(target.dataset.event)
      else if (target?.dataset.more) {
        // Redrawing the content detaches the button under the click; the map, which
        // hears the click next, can no longer tell it came from the popup, takes it for a
        // click on the map and closes the popup. So it stops here.
        L.DomEvent.stopPropagation(click)
        expanded.current.add(key)
        popup.update()
        // On to the first event that was hidden, for a keyboard user.
        popup.getElement().querySelectorAll('.map-pop-event')[POPUP_SHOWN]?.focus()
      }
    }
  }

  function openGroup(key) {
    const m = map.current
    const entry = markers.current.get(key)
    if (!m || !entry) return
    const bounds = L.latLngBounds(entry.group.places.map((place) => [place.lat, place.lng]))
    const max = m.getMaxZoom()
    if (Math.min(m.getBoundsZoom(bounds, false, L.point(96, 96)), max) > m.getZoom() + 0.2) {
      m.closePopup()
      m.fitBounds(bounds, { padding: [48, 48], maxZoom: max })
      return
    }
    const popup = L.popup(POPUP_OPTIONS)
      .setLatLng([entry.group.lat, entry.group.lng])
      .setContent(() => {
        const group = markers.current.get(key)?.group ?? entry.group
        return popupHtml(group.events, expanded.current.has(key), group.places.length)
      })
      .openOn(m)
    groupList.current = { key, popup }
    wirePopup(popup, key)
  }

  // The places follow the events; the view is fitted again only for new filters.
  useEffect(() => {
    const m = map.current
    const places = groupByPlace(events)
    all.current = places

    // Fit for a new fitKey (or, with none, a new set of places), and the first time
    // there are pins at all.
    const key = fitKey ?? places.map((p) => p.key).join(';')
    if (fitted.current !== key && places.length > 0) {
      fitted.current = key
      expanded.current.clear()
      m.closePopup()
      const framed = frame === 'campus' ? campusFrame(places) : { places, campus: false }
      campus.current = framed.campus
      fitTo(framed.places)
    }
    draw.current()
    report.current()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events, fitKey])

  function fitTo(places) {
    const m = map.current
    if (!m || places.length === 0) return
    if (places.length === 1) {
      fitZoom.current = zoom
      m.setView([places[0].lat, places[0].lng], zoom)
      return
    }
    const bounds = L.latLngBounds(places.map((p) => [p.lat, p.lng]))
    const pad = { top: 36, right: 36, bottom: 36, left: 36, ...fitPadding }
    const topLeft = L.point(pad.left, pad.top)
    const bottomRight = L.point(pad.right, pad.bottom)
    // The zoom the fit lands on, known before its animation ends.
    fitZoom.current = Math.min(m.getBoundsZoom(bounds, false, topLeft.add(bottomRight)), 16)
    m.fitBounds(bounds, { paddingTopLeft: topLeft, paddingBottomRight: bottomRight, maxZoom: 16 })
  }

  if (controlRef) {
    controlRef.current = {
      /** Every pin in view. */
      fitAll: () => {
        campus.current = false
        fitTo(all.current)
        report.current()
      },
    }
  }

  return (
    <div
      ref={box}
      className={`place-map${interactive ? '' : ' place-map-still'} ${className}`}
      role={interactive ? 'region' : 'img'}
      aria-label={label}
    />
  )
}
