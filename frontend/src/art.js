// The look of an event without a usable photo (most of them), shared by every surface
// through components/EventArt.jsx: a poster in the category's colors (styles.css .art,
// built on the --cat-<slug>-solid tokens) with the category's own pattern and icon, and,
// where there is room, the date and the source. Pure data and functions, no DOM: the
// component draws them, and PlaceMap's popups (HTML strings) use artTileHtml.
//
// Seeded by the event's id and title, so an event looks the same on every visit and
// two events of one category still differ a little (where the glow sits, the angle).
import { compactTimeRange, eventSpan, monthDay, sourceLabel } from './format.js'

/** The categories the art knows (contracts/taxonomy.json); anything else draws as 'other'. */
export const ART_CATEGORIES = ['career', 'academic', 'social', 'arts', 'wellness', 'community', 'other']

/** The art's category for an event: its own, or 'other' for none or an unknown slug. */
export function artCategory(event) {
  return ART_CATEGORIES.includes(event?.category) ? event.category : 'other'
}

/**
 * Each category's icon, as the `d` of its paths on a 24px grid (stroked, round caps,
 * like components/icons.jsx). Paths only, so the React component and the popups' HTML
 * strings draw exactly the same marks.
 */
export const CATEGORY_ICONS = {
  // A briefcase.
  career: [
    'M5 7.5h14a2 2 0 0 1 2 2v8.5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9.5a2 2 0 0 1 2-2z',
    'M9 7.5V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v1.5',
    'M3 13h18',
    'M10.5 13v1.5h3V13',
  ],
  // A mortarboard.
  academic: [
    'M2.5 9.5L12 5l9.5 4.5L12 14z',
    'M6.5 11.8v4.4c0 1.4 2.5 2.8 5.5 2.8s5.5-1.4 5.5-2.8v-4.4',
    'M21.5 9.5v5',
  ],
  // A party popper.
  social: [
    'M4 20l3.8-10.6 6.8 6.8z',
    'M13.5 7c1-1.2 1.2-2.5.6-3.7',
    'M17 10.5c1.2-1 2.5-1.2 3.7-.6',
    'M11 4.5h.01M19.5 4.5h.01M20 14h.01',
    'M15.5 8.5l2.5-2.5',
  ],
  // A painter's palette.
  arts: [
    'M12 3.5c-4.9 0-8.5 3.6-8.5 8.3 0 4.7 3.8 8.2 8.4 8.2 1.1 0 1.8-.7 1.8-1.6 0-.5-.2-.8-.5-1.2-.3-.3-.5-.7-.5-1.1 0-.9.7-1.6 1.6-1.6h2.1c2.7 0 4.6-1.9 4.6-4.4 0-3.9-4-6.6-9-6.6z',
    'M7.6 12h.01M9.5 8h.01M14 7.3h.01M17 10.3h.01',
  ],
  // A leaf.
  wellness: [
    'M19.5 4.5C10 4.5 4.5 9 4.5 15.2c0 1.5.3 2.8.9 3.9 1.1.6 2.4.9 3.9.9C15.5 20 19.5 14.5 19.5 4.5z',
    'M4.5 20.5c3-4.6 6.7-8 10.5-10.5',
  ],
  // Three people, side by side.
  community: [
    'M12 11a2.6 2.6 0 1 0 0-5.2 2.6 2.6 0 0 0 0 5.2z',
    'M7.2 19.5c.3-3 2.2-5 4.8-5s4.5 2 4.8 5',
    'M5.6 11.6a2.1 2.1 0 1 1 1.6-3.6',
    'M2.5 18c.2-2.1 1.3-3.6 3.1-4.1',
    'M18.4 11.6a2.1 2.1 0 1 0-1.6-3.6',
    'M21.5 18c-.2-2.1-1.3-3.6-3.1-4.1',
  ],
  // A calendar page.
  other: [
    'M5.5 5.5h13a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2z',
    'M3.5 10h17M8 3.5v4M16 3.5v4',
    'M8 14h.01M12 14h.01M16 14h.01M8 17h.01M12 17h.01',
  ],
}

/** A small string hash (FNV-1a): the seed for an event's art, and an avatar's color. */
export function hashSeed(text) {
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

/**
 * The few things that differ between two events of one category, as CSS custom
 * properties for the art's root (styles.css .art): where its glow sits (in one of the
 * upper corners, so it never washes out the date in the middle), the gradient's angle
 * (within 20 degrees of upright),
 * the tilt of the big icon and the pattern's offset. Stable for a given event.
 */
export function artVars(event) {
  const seed = hashSeed(`${event?.id ?? ''}:${event?.title ?? ''}`)
  const pick = (shift, span) => ((seed >>> shift) & 0xff) / 255 * span
  const left = seed & 1
  return {
    '--art-gx': `${Math.round(left ? 6 + pick(1, 22) : 72 + pick(1, 22))}%`,
    '--art-gy': `${Math.round(pick(9, 26))}%`,
    '--art-angle': `${Math.round(-20 + pick(17, 40))}deg`, // deep at the foot, light at the top
    '--art-tilt': `${Math.round(-18 + pick(4, 14))}deg`,
    '--art-shift': `${Math.round(pick(12, 24))}px ${Math.round(pick(20, 24))}px`,
  }
}

const WEEKDAY = new Intl.DateTimeFormat(undefined, { weekday: 'short' })
const SHORT_DAY = new Intl.DateTimeFormat(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
const shortDay = (d) =>
  SHORT_DAY.formatToParts(d)
    .filter((part) => part.type !== 'literal')
    .map((part) => part.value)
    .join(' ')

/**
 * The poster's date block, three short lines (the art upper-cases the first):
 *   timed          'Fri · NOV' / '21' / '12–1 PM'
 *   all day        'Sat · NOV' / '21' / 'All day'
 *   several days   'Fri · NOV' / '20' / 'to Sun Nov 22', or, once it has begun,
 *                  'Until · DEC' / '20' / 'On now' (an exhibition: the day it closes)
 * In the viewer's time zone and clock.
 */
export function artDate(event, now = new Date()) {
  const span = eventSpan(event)
  if (span.multiDay && span.start <= now) {
    const last = monthDay(span.last.toISOString())
    return { top: `Until · ${last.month}`, day: String(last.day), time: 'On now' }
  }
  const { month, day } = monthDay(event.start_time)
  const top = `${WEEKDAY.format(span.start)} · ${month}`
  if (span.multiDay) return { top, day: String(day), time: `to ${shortDay(span.last)}` }
  if (span.allDay) return { top, day: String(day), time: 'All day' }
  return { top, day: String(day), time: compactTimeRange(span.start, span.end) }
}

/** The source's short name for the poster's foot ('Harvard Gazette'); '' for none. */
export const artSource = (event) => sourceLabel(event?.source_id)

const escapeHtml = (text) =>
  String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

/** The category icon as an SVG string, for HTML built outside React. */
export function artIconSvg(category, className = 'art-icon') {
  const paths = (CATEGORY_ICONS[category] ?? CATEGORY_ICONS.other).map((d) => `<path d="${d}"/>`).join('')
  return (
    `<svg class="${className}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ` +
    `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${paths}</svg>`
  )
}

/**
 * A small square of art as an HTML string, for the map's popups (Leaflet takes HTML):
 * the same markup EventArt draws at tile size, the photo cropped over it when there is
 * one. The photo starts hidden; PlaceMap shows it once it loads and drops it if it fails.
 * `title` is a tooltip for the square (the category's name).
 */
export function artTileHtml(event, { className = '', title = '' } = {}) {
  const category = artCategory(event)
  const vars = Object.entries(artVars(event))
    .map(([name, value]) => `${name}:${value}`)
    .join(';')
  const photo = event.image_url
    ? `<img class="art-photo" src="${escapeHtml(event.image_url)}" alt="" loading="lazy" decoding="async" draggable="false">`
    : ''
  return (
    `<span class="art art-${category} art-fit-cover${className ? ` ${className}` : ''}" style="${vars}"${title ? ` title="${escapeHtml(title)}"` : ''}>` +
    '<span class="art-texture" aria-hidden="true"></span>' +
    `<span class="art-face" aria-hidden="true"><span class="art-emblem">${artIconSvg(category)}</span></span>` +
    `${photo}</span>`
  )
}
