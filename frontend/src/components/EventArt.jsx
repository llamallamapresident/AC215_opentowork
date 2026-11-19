// An event's picture, the same on every surface: Catalog's tiles (through Thumbnail),
// the event panel's banner, the deck, Chat's cards and rows, the daily pop-up, Saved.
//
// Most events have no photo, so the art is designed to stand on its own, like a poster:
// the category's colors as a deep gradient with a glow (styles.css .art, on the
// --cat-<slug>-solid tokens, the same in both themes, since it is a picture), the
// category's own pattern, and its icon (art.js CATEGORY_ICONS). What else it shows
// follows its size, through container queries on .art-face:
//   poster  (about 200 x 190 and up)  the date as a poster, "FRI · NOV / 21 / 12–1 PM",
//                                      the big icon behind it, the source at the foot
//   strip   (wide and short)           "21 | FRI · NOV / 12–1 PM", the big icon behind
//   tile    (anything smaller)         the category's icon, centred
// A photo, when there is one and it loads, covers the art: shown whole over a blurred
// copy of itself (`fit="contain"`, the default: many listings are posters whose own
// title and date a crop would cut), or cropped to fill (`fit="cover"`, small squares).
// The art shows while the photo loads and stays when it fails. All of it is decorative
// (aria-hidden, alt=""): the card around it says the same in words. `children` sit on
// top of it (a chip, a state pill) and keep their own semantics.
//
// `photo={false}` draws the art alone (the deck places its own photo), `eager` loads the
// photo at once with high priority (the pop-up, which preloads it too).
import { memo, useLayoutEffect, useRef, useState } from 'react'
import { CATEGORY_ICONS, artCategory, artDate, artSource, artVars } from '../art.js'

/** A category's icon (art.js CATEGORY_ICONS), stroked in currentColor. */
export function CategoryIcon({ category, className }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {(CATEGORY_ICONS[category] ?? CATEGORY_ICONS.other).map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  )
}

/** The art without the photo: pattern, icon, date and source. Never changes for an event. */
const ArtFace = memo(function ArtFace({ event, category }) {
  const date = artDate(event)
  const source = artSource(event)
  return (
    <span className="art-face" aria-hidden="true">
      <CategoryIcon category={category} className="art-mark" />
      <span className="art-emblem">
        <CategoryIcon category={category} className="art-icon" />
      </span>
      <span className="art-date">
        <span className="art-date-top">{date.top}</span>
        <span className="art-date-day">{date.day}</span>
        <span className="art-date-time">{date.time}</span>
      </span>
      {source && <span className="art-source">{source}</span>}
    </span>
  )
})

function EventArt({ event, photo = true, fit = 'contain', eager = false, className = '', style, children }) {
  const url = photo && event.image_url ? event.image_url : null
  // Keyed by the URL, so an element reused for another event starts over.
  const [load, setLoad] = useState({ url, state: 'loading' }) // 'loading' | 'loaded' | 'broken'
  const state = load.url === url ? load.state : 'loading'
  const img = useRef(null)
  // A photo already in the cache (the pop-up preloads them) shows from the first paint.
  useLayoutEffect(() => {
    if (url && img.current?.complete && img.current.naturalWidth > 0) setLoad({ url, state: 'loaded' })
  }, [url])

  const category = artCategory(event)
  const showPhoto = Boolean(url) && state !== 'broken'
  const loaded = showPhoto && state === 'loaded'
  // art-bare: no photo to wait for (none, or it failed), so a surface can size for the art.
  const classes = ['art', `art-${category}`, `art-fit-${fit}`, loaded ? 'art-photo-in' : '', showPhoto ? '' : 'art-bare', className]
    .filter(Boolean)
    .join(' ')

  return (
    <div className={classes} style={{ ...artVars(event), ...style }}>
      <span className="art-texture" aria-hidden="true" />
      <ArtFace event={event} category={category} />
      {showPhoto && fit === 'contain' && (
        <img className="art-backdrop" src={url} alt="" aria-hidden="true" draggable="false" decoding="async" loading={eager ? 'eager' : 'lazy'} />
      )}
      {showPhoto && (
        <img
          ref={img}
          className="art-photo"
          src={url}
          alt=""
          draggable="false"
          decoding="async"
          loading={eager ? 'eager' : 'lazy'}
          fetchPriority={eager ? 'high' : undefined}
          onLoad={() => setLoad({ url, state: 'loaded' })}
          onError={() => setLoad({ url, state: 'broken' })}
        />
      )}
      {children}
    </div>
  )
}

export default EventArt
