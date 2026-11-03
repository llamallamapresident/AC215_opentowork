// The square image for an event, on tiles and at the top of the panel. The colored
// square with the event's initials is always drawn; the image, when there is one, sits on
// top of it, cropped to a centered square. If the URL loads, the image covers the
// initials, which are then hidden so a logo with a transparent background does not show
// them through. If it fails (the fixtures point at example.edu), the image is dropped and
// the initials stay, with the source's mark in the corner (SourceBadge) so even an
// imageless tile carries a logo. So there is never an empty square, not even while a
// slow request is still deciding. The color follows the category.
import { useState } from 'react'
import { initials } from '../format.js'
import SourceBadge from './SourceBadge.jsx'

// `banner` makes it the panel's larger square, as wide as fits up to 320px (styles.css).
export default function Thumbnail({ event, size = 96, banner = false }) {
  const [broken, setBroken] = useState(false)
  const [loaded, setLoaded] = useState(false)

  return (
    <div
      className={`thumb thumb-${event.category ?? 'other'}${banner ? ' thumb-banner' : ''}${loaded ? ' thumb-loaded' : ''}`}
      style={banner ? undefined : { width: size, height: size, fontSize: Math.round(size * 0.27) }}
    >
      <span aria-hidden="true">{initials(event.title)}</span>
      {event.image_url && !broken && (
        <img src={event.image_url} alt="" loading="lazy" onLoad={() => setLoaded(true)} onError={() => setBroken(true)} />
      )}
      {(!event.image_url || broken) && (
        <SourceBadge event={event} size={banner ? 30 : Math.max(20, Math.round(size * 0.24))} />
      )}
    </div>
  )
}
