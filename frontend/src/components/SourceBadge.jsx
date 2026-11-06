// The source's mark, so no card is ever bare art: a round badge that tries the
// source's favicon (by the event page's domain) and falls back to the Yardbird
// mark. The favicon sits on top of the brand mark and hides it only once it has
// actually loaded, so a slow or missing icon never leaves an empty circle or a
// broken-image glyph. One verdict per domain is kept for the session, so a feed
// of fifty cards from six sources costs six lookups; in mock mode nothing is
// fetched at all and the brand mark shows immediately.
import { useState } from 'react'
import { USE_MOCK } from '../api.js'

// domain -> 'ok' | 'bad', settled by the first card that tried it.
const verdicts = new Map()

/** The host a URL points at, without a leading www; null when it has none. */
export function sourceDomain(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '') || null
  } catch {
    return null
  }
}

export const faviconUrl = (domain) => `https://icons.duckduckgo.com/ip3/${domain}.ico`

/** Whether a badge should even try the favicon, given what the session has learned. */
export function shouldTryFavicon(domain, cache = verdicts, mock = USE_MOCK) {
  return Boolean(domain) && !mock && cache.get(domain) !== 'bad'
}

export function settleFavicon(domain, ok, cache = verdicts) {
  cache.set(domain, ok ? 'ok' : 'bad')
}

export default function SourceBadge({ event, size = 48 }) {
  const domain = sourceDomain(event.source_url)
  const [state, setState] = useState(() =>
    (shouldTryFavicon(domain) ? (verdicts.get(domain) === 'ok' ? 'loaded' : 'trying') : 'brand'))

  return (
    <span className="source-badge" style={{ width: size, height: size }} aria-hidden="true">
      {state !== 'loaded' && <img className="source-badge-brand" src="/logo.svg" alt="" draggable="false" />}
      {state !== 'brand' && (
        <img
          className={`source-badge-icon${state === 'loaded' ? ' on' : ''}`}
          src={faviconUrl(domain)}
          alt=""
          loading="lazy"
          draggable="false"
          onLoad={() => {
            settleFavicon(domain, true)
            setState('loaded')
          }}
          onError={() => {
            settleFavicon(domain, false)
            setState('brand')
          }}
        />
      )}
    </span>
  )
}
