// The square image for an event. The colored square with the event's initials is
// always drawn; the image, when there is one, sits on top of it. If the URL loads, the
// image covers the initials. If it fails (the fixtures point at example.edu), the image
// is dropped and the initials stay. So there is never an empty square, not even while
// a slow request is still deciding. The color follows the category.
import { useState } from 'react'
import { initials } from '../format.js'

// `banner` fills the width of its container instead (the event panel's header image).
export default function Thumbnail({ event, size = 96, banner = false }) {
  const [broken, setBroken] = useState(false)

  return (
    <div
      className={`thumb thumb-${event.category ?? 'other'}${banner ? ' thumb-banner' : ''}`}
      style={banner ? undefined : { width: size, height: size, fontSize: Math.round(size * 0.27) }}
    >
      <span aria-hidden="true">{initials(event.title)}</span>
      {event.image_url && !broken && (
        <img src={event.image_url} alt="" loading="lazy" onError={() => setBroken(true)} />
      )}
    </div>
  )
}
