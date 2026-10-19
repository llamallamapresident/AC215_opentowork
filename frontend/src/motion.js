// Smooth layout changes with the browser's View Transitions API.
//
// A view transition snapshots the page, applies a change, and animates each named element
// (every tile is named tile-<id>, the panel event-panel) from where it was to where it
// is now. So when the panel opens and the list narrows, or the list regroups by day, every
// tile glides to its new place instead of jumping. The animations themselves are CSS
// (styles.css, "View transitions").
//
// Navigations get this from react-router's `viewTransition` option (links, setSearchParams).
// State changes that are not navigations, such as a tile leaving the list after
// "Not for me", go through withViewTransition below.
//
// Browsers without the API, and viewers who ask for reduced motion, get the change
// instantly; styles.css then falls back to simpler CSS animations.
import { useLayoutEffect, useState } from 'react'
import { flushSync } from 'react-dom'

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

export const canViewTransition = () => typeof document !== 'undefined' && 'startViewTransition' in document

/** Run a React state update inside a view transition, when the browser has them. */
export function withViewTransition(update) {
  if (!canViewTransition() || reduceMotion()) {
    update()
    return
  }
  // flushSync: the browser takes its "after" snapshot as soon as the callback returns, so
  // React must have rendered the change by then.
  document.startViewTransition(() => flushSync(update))
}

/** The view-transition-name for an event's tile. */
export const tileTransitionName = (id) => `tile-${id}`

// Only elements near the screen get a view-transition-name. Every named element is
// captured and animated separately, and naming all ~240 tiles made each transition spend
// 200 to 450 ms capturing before anything moved. Off-screen tiles cannot be seen gliding
// anyway; they go along with the rest of the page.
const callbacks = new Map()
let observer = null

const MARGIN = 300

/** True while the element is on screen or within 300px of it. */
export function useNearViewport(ref) {
  const [near, setNear] = useState(false)
  // A layout effect, measured right away: an element that mounts inside a transition must
  // be named before the browser takes its "after" snapshot, which is before an
  // IntersectionObserver would first report.
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const box = el.getBoundingClientRect()
    setNear(box.bottom > -MARGIN && box.top < window.innerHeight + MARGIN)
    if (!('IntersectionObserver' in window)) return undefined
    observer ??= new IntersectionObserver(
      (entries) => entries.forEach((entry) => callbacks.get(entry.target)?.(entry.isIntersecting)),
      { rootMargin: `${MARGIN}px 0px` },
    )
    callbacks.set(el, setNear)
    observer.observe(el)
    return () => {
      observer.unobserve(el)
      callbacks.delete(el)
    }
  }, [ref])
  return near
}
