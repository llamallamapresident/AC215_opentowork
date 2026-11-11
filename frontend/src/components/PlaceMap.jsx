// Maps of event places, drawn with Leaflet on OpenStreetMap tiles (no API key).
//
// The extractor adds coordinates to an event's place when it can find them with
// confidence (extractor/geocode.py): location_lat / location_lng. Events without
// them are never guessed onto the map; the panel keeps its Google Maps link for those.
//
//   <PlaceMap events={[event]} />                  one pin, in the event panel
//   <PlaceMap events={events} onPick={openEvent} /> many pins, on the Map page
//
// Events at the same coordinates share one pin, whose popup lists them all.
import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

const HARVARD_YARD = [42.3744, -71.1169]
const TILES = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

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

// A crimson dot drawn in CSS (styles.css .map-pin), so no marker images to bundle.
function pin(count) {
  return L.divIcon({
    className: 'map-pin',
    html: count > 1 ? `<span>${count}</span>` : '',
    iconSize: count > 1 ? [26, 26] : [18, 18],
  })
}

const escape = (text) =>
  String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

export default function PlaceMap({ events, onPick, zoom = 16, className = '' }) {
  const box = useRef(null)
  const map = useRef(null)
  const layer = useRef(null)
  const pick = useRef(onPick)
  pick.current = onPick

  // One Leaflet map for the component's life.
  useEffect(() => {
    map.current = L.map(box.current, { scrollWheelZoom: false, zoomControl: true }).setView(HARVARD_YARD, 15)
    L.tileLayer(TILES, { attribution: ATTRIBUTION, maxZoom: 19 }).addTo(map.current)
    layer.current = L.layerGroup().addTo(map.current)
    // The panel slides in: measure again once it has its final size.
    const resize = new ResizeObserver(() => map.current?.invalidateSize())
    resize.observe(box.current)
    return () => {
      resize.disconnect()
      map.current.remove()
      map.current = null
    }
  }, [])

  // Pins follow the events.
  useEffect(() => {
    const places = groupByPlace(events)
    layer.current.clearLayers()
    for (const place of places) {
      const marker = L.marker([place.lat, place.lng], { icon: pin(place.events.length), keyboard: true })
      if (pick.current) {
        const items = place.events
          .map((e) => `<li><button type="button" data-event="${escape(e.id)}">${escape(e.title)}</button></li>`)
          .join('')
        const name = escape(place.events[0].location_name ?? '')
        marker.bindPopup(`<div class="map-popup">${name ? `<strong>${name}</strong>` : ''}<ul>${items}</ul></div>`)
        marker.on('popupopen', (e) => {
          e.popup.getElement()?.querySelectorAll('button[data-event]').forEach((button) => {
            button.onclick = () => pick.current?.(button.dataset.event)
          })
        })
      }
      marker.addTo(layer.current)
    }
    if (places.length === 1) map.current.setView([places[0].lat, places[0].lng], zoom)
    else if (places.length > 1) map.current.fitBounds(places.map((p) => [p.lat, p.lng]), { padding: [30, 30], maxZoom: 16 })
  }, [events, zoom])

  return <div ref={box} className={`place-map ${className}`} role="region" aria-label="Map of event places" />
}
