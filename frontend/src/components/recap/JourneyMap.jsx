// The recap's map: every place they went to, and the flight path between them in the
// order they went, drawn as it plays: a curved hop from each event's place to the next
// one's (recap.js arcPoints), each place's pin popping up as the path reaches it. The
// place they went to most (twice or more) wears a pulsing ring: their home base.
//
// Leaflet on OpenStreetMap tiles, like PlaceMap (no API key), with the tiles turned dark
// by a CSS filter on the story's slides and in the dark theme (styles/recap.css). It is
// a picture, not a control: no dragging, zooming or keyboard, so a tap on a story slide
// still moves the story on. On the report (`interactive`) each pin names its place on
// hover. Changing `replayKey` plays the flight again.
//
// How the drawing works: Leaflet draws each hop as an SVG <path>. A dash as long as the
// whole path, offset by its whole length, hides it; animating the offset to 0 draws it
// from start to end. The hops run one after another, and once one has landed its dash
// is cleared, so the finished map is plain lines.
import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { HARVARD_YARD } from '../PlaceMap.jsx'
import { arcPoints, journey, plural } from '../../recap.js'

const TILES = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
const START_MS = 600 // the slide settles in first
const HOP_MS = 480 // one hop's flight
const HOP_GAP_MS = 70 // the pause on landing
const MAX_FLIGHT_MS = 6500 // a long month flies faster, so the story's slide still holds it

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

// At a fractional zoom the browser scales the tiles and leaves hairline seams between
// them, which a dark filter makes stand out: each tile is drawn a pixel larger than its
// slot so neighbours overlap (PlaceMap's SeamlessTiles does the same).
const SeamlessTiles = L.TileLayer.extend({
  _initTile(tile) {
    L.TileLayer.prototype._initTile.call(this, tile)
    const size = this.getTileSize()
    tile.style.width = `${size.x + 1}px`
    tile.style.height = `${size.y + 1}px`
  },
})

/** A place's pin: bigger for more visits, with the count written in it from two. */
function pinIcon(place, home) {
  const size = place.count >= 3 ? 30 : place.count === 2 ? 24 : 16
  return L.divIcon({
    className: `recap-pin${home ? ' recap-pin-home' : ''}`,
    html: `<span class="recap-pin-face">${place.count > 1 ? place.count : ''}</span>`,
    iconSize: [size, size],
  })
}

export default function JourneyMap({ events, play = true, interactive = false, replayKey = 0, className = '', label }) {
  const box = useRef(null)

  useEffect(() => {
    const el = box.current
    const { places, stops, hops } = journey(events)
    const map = L.map(el, {
      zoomControl: false,
      dragging: false,
      touchZoom: false,
      scrollWheelZoom: false,
      doubleClickZoom: false,
      boxZoom: false,
      keyboard: false,
      zoomSnap: 0.25,
    })
    new SeamlessTiles(TILES, { attribution: ATTRIBUTION, maxZoom: 19 }).addTo(map)
    // The credits stay readable and clickable, but out of the Tab order.
    for (const link of el.querySelectorAll('.leaflet-control-attribution a')) link.tabIndex = -1

    if (places.length === 0) map.setView(HARVARD_YARD, 14)
    else if (places.length === 1) map.setView([places[0].lat, places[0].lng], 15)
    else map.fitBounds(L.latLngBounds(places.map((p) => [p.lat, p.lng])), { padding: [40, 40], maxZoom: 16 })

    // The home base: the most visited place, when it was visited more than once.
    const home = places.reduce((best, p) => (p.count >= 2 && p.count > (best?.count ?? 0) ? p : best), null)
    const markers = new Map()
    for (const place of places) {
      const marker = L.marker([place.lat, place.lng], {
        icon: pinIcon(place, place === home),
        interactive,
        keyboard: false,
        riseOnHover: interactive,
      })
      if (interactive) {
        marker.bindTooltip(`${place.name} · ${plural(place.count, 'visit')}`, { direction: 'top', offset: [0, -8], className: 'recap-tip' })
      }
      marker.addTo(map)
      markers.set(place.key, marker)
    }
    const lines = hops.map(({ from, to }) =>
      L.polyline(arcPoints([from.lat, from.lng], [to.lat, to.lng]), { className: 'recap-hop', interactive: false, weight: 2.5 }).addTo(map),
    )

    const timers = []
    const animations = []
    const reveal = (place) => markers.get(place.key)?.getElement()?.classList.add('recap-pin-on')
    if (!play || reduceMotion() || typeof el.animate !== 'function') {
      places.forEach(reveal)
    } else {
      // Pins wait, hidden, for the path to reach them (styles/recap.css .recap-map-playing).
      el.classList.add('recap-map-playing')
      const scale = Math.min(1, MAX_FLIGHT_MS / Math.max(1, hops.length * (HOP_MS + HOP_GAP_MS)))
      const hopMs = HOP_MS * scale
      const step = (HOP_MS + HOP_GAP_MS) * scale
      const landed = new Set()
      const revealAt = (place, at) => {
        if (landed.has(place.key)) return
        landed.add(place.key)
        timers.push(setTimeout(() => reveal(place), at))
      }
      if (stops[0]) revealAt(stops[0], START_MS - 200)
      hops.forEach((hop, i) => {
        const delay = START_MS + i * step
        const path = lines[i].getElement()
        if (path?.getTotalLength) {
          const length = path.getTotalLength()
          path.style.strokeDasharray = `${length} ${length}`
          path.style.strokeDashoffset = `${length}`
          const flight = path.animate([{ strokeDashoffset: length }, { strokeDashoffset: 0 }], {
            duration: hopMs,
            delay,
            easing: 'cubic-bezier(0.45, 0, 0.25, 1)',
            fill: 'forwards',
          })
          flight.finished.then(
            () => {
              path.style.strokeDasharray = ''
              path.style.strokeDashoffset = ''
              flight.cancel()
            },
            () => {},
          )
          animations.push(flight)
        }
        revealAt(hop.to, delay + hopMs - 60)
      })
    }

    // The page lays the map out after it mounts (a slide comes in, a card resizes).
    const resize = new ResizeObserver(() => map.invalidateSize())
    resize.observe(el)
    return () => {
      resize.disconnect()
      timers.forEach(clearTimeout)
      animations.forEach((a) => a.cancel())
      el.classList.remove('recap-map-playing')
      map.remove()
    }
  }, [events, play, interactive, replayKey])

  return <div ref={box} className={`recap-map${className ? ` ${className}` : ''}`} role="img" aria-label={label} />
}
