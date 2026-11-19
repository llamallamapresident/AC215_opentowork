// Implicit signals: what the user did short of a decision, batched to POST /signals.
// Which cards were actually seen (impression), how long each genuinely held the screen
// (dwell), which were opened (detail), which links were followed (link), which were
// actively flicked away (pass). The recommender reads these as weak evidence; an
// explicit like, dislike or RSVP always outweighs them (recommender/engagement.py).
//
// Honesty rules, applied client-side before the server caps anything:
// - The dwell clock PAUSES while the tab is hidden, while the user has been idle for
//   30 s (no pointer, key, wheel, scroll or touch anywhere), and while the card is off
//   screen. One continuous look is capped at 120 s. A page left open overnight
//   therefore reports minutes, not hours.
// - The clock also pauses while a dialog covers the page (Modal.jsx isModalOpen: the
//   daily picks, the event panel's sheet, a filter sheet): an IntersectionObserver
//   cannot see that a card is hidden under one, so the tracker asks. A card that comes
//   into view under a dialog makes its impression only once the dialog is gone.
// - An impression fires once per (event, surface) per page load, at >= 50% visible.
// - `position` is the card's rank as rendered, so learning from these signals can
//   control for position bias (top cards get attention for free).
//
// Signals are best-effort: every send failure is swallowed, nothing here may ever
// break the UI. Queued entries flush every 5 s, and on tab hide via fetch keepalive
// (sendBeacon cannot carry the Authorization header).
import { useEffect, useRef } from 'react'
import api, { USE_MOCK } from './api.js'
import { getToken } from './auth.js'
import { isModalOpen } from './components/Modal.jsx'

export const FLUSH_MS = 5_000
export const IDLE_MS = 30_000
export const VIEW_CAP_MS = 120_000
export const QUEUE_CAP = 200
const MIN_DWELL_MS = 300 // glanced past: not worth a row

/** One card's attention clock: accumulates while running, each run capped at VIEW_CAP_MS. */
export class DwellClock {
  constructor() {
    this.total = 0
    this.since = null // timestamp while running, null while paused
  }

  start(now = Date.now()) {
    this.since ??= now
  }

  pause(now = Date.now()) {
    if (this.since !== null) {
      this.total += Math.min(Math.max(now - this.since, 0), VIEW_CAP_MS)
      this.since = null
    }
  }

  /** Stop and hand over everything counted so far; the clock starts over. */
  take(now = Date.now()) {
    this.pause(now)
    const ms = Math.round(this.total)
    this.total = 0
    return ms
  }
}

// -- the queue --------------------------------------------------------------------

let queue = []
let flushTimer = null

/** Queue one signal: {event_id, kind, ms?, surface, position?}. */
export function recordSignal(signal) {
  // Signed out (or the session just ended): nothing to attribute it to. The mock
  // keeps its own token, so mock mode still records.
  if (!getToken()) return
  if (queue.length >= QUEUE_CAP) return
  queue.push(signal)
  flushTimer ??= setTimeout(() => flush(), FLUSH_MS)
}

/** Dwell rows for the same card and surface in one batch collapse into one. */
export function coalesce(signals) {
  const out = []
  const dwells = new Map()
  for (const s of signals) {
    if (s.kind !== 'dwell') {
      out.push(s)
      continue
    }
    const key = `${s.event_id} ${s.surface}`
    const prior = dwells.get(key)
    if (prior) {
      prior.ms += s.ms
      prior.position = s.position ?? prior.position
    } else {
      const copy = { ...s }
      dwells.set(key, copy)
      out.push(copy)
    }
  }
  return out
}

/** Send everything queued. `keepalive` for the tab-hide flush, so it survives unload. */
export function flush({ keepalive = false } = {}) {
  if (flushTimer) {
    clearTimeout(flushTimer)
    flushTimer = null
  }
  if (queue.length === 0) return
  const batch = coalesce(queue)
  queue = []
  // Best-effort by design: a lost batch is a few weak signals, never worth an error.
  Promise.resolve(api.postSignals(batch, { keepalive })).catch(() => {})
}

// -- the shared dwell / impression tracker ------------------------------------------

// All running clocks, so visibility and idleness can pause every one at once.
// el -> { eventId, surface, position, clock, visible, onExit }
const watched = new Map()
const impressed = new Set() // "surface:eventId", once per page load
let observer = null
let idleTimer = null
let idle = false
let covered = false // a dialog is open over the page
let listening = false

function running() {
  return [...watched.values()].filter((card) => card.visible)
}

function pauseAll() {
  for (const card of running()) card.clock.pause()
}

function resumeAll() {
  if (document.hidden || idle || covered) return
  for (const card of running()) {
    impress(card)
    card.clock.start()
  }
}

/** Follow dialogs opening and closing: every clock stops under one and starts again
 *  when it goes. Cheap enough to call on any hint that one may have. */
function syncCovered() {
  const now = isModalOpen()
  if (now === covered) return
  covered = now
  if (covered) pauseAll()
  else resumeAll()
}

function onActivity() {
  if (idle) {
    idle = false
    resumeAll()
  }
  clearTimeout(idleTimer)
  idleTimer = setTimeout(() => {
    idle = true
    pauseAll()
  }, IDLE_MS)
}

function listen() {
  if (listening) return
  listening = true
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      // The user may never come back: report what was watched so far, keepalive.
      for (const card of watched.values()) sendDwell(card)
      flush({ keepalive: true })
    } else {
      resumeAll()
    }
  })
  window.addEventListener('pagehide', () => {
    for (const card of watched.values()) sendDwell(card)
    flush({ keepalive: true })
  })
  for (const type of ['pointermove', 'pointerdown', 'keydown', 'wheel', 'scroll', 'touchstart']) {
    window.addEventListener(type, onActivity, { passive: true, capture: true })
  }
  // A dialog opening or closing shows in the DOM: Modal portals into <body> and makes
  // the rest of the page inert while it is open. Two narrow observers, so the app's own
  // rendering never wakes them.
  if (typeof MutationObserver === 'function' && document.body) {
    new MutationObserver(syncCovered).observe(document.body, { childList: true })
    new MutationObserver(syncCovered).observe(document.body, { attributes: true, attributeFilter: ['inert'], subtree: true })
  }
  covered = isModalOpen()
  onActivity()
}

// "surface:eventId" -> every look at that card this page load, added up. A card is
// watched afresh whenever the page re-renders it (a new position, the list refreshed)
// and can scroll in and out of view many times; how long the user has looked at it
// is the sum, not the latest stretch.
const looked = new Map()

/** Report the dwell counted so far. `exit` when the card itself left the screen: only
 *  then does the surface hear `onExit(ms, total)`, total being the whole look so far.
 *  A hidden tab, a re-render or leaving the page is the clock stopping, not the user
 *  moving on from the card. */
function sendDwell(card, { exit = false } = {}) {
  const ms = card.clock.take()
  const key = `${card.surface}:${card.eventId}`
  const total = (looked.get(key) ?? 0) + ms
  looked.set(key, total)
  if (ms < MIN_DWELL_MS) return
  recordSignal({ event_id: card.eventId, kind: 'dwell', ms, surface: card.surface, position: card.position })
  if (exit) card.onExit?.(ms, total)
}

/** The card's impression, once per (surface, event) per page load. */
function impress(card) {
  const key = `${card.surface}:${card.eventId}`
  if (impressed.has(key)) return
  impressed.add(key)
  recordSignal({ event_id: card.eventId, kind: 'impression', surface: card.surface, position: card.position })
}

function seen(card, visible) {
  syncCovered()
  card.visible = visible
  if (visible) {
    // Under a dialog the card is in view but not seen: resumeAll catches up once it closes.
    if (covered) return
    impress(card)
    if (!document.hidden && !idle) card.clock.start()
  } else {
    sendDwell(card, { exit: true })
  }
}

/**
 * Watch one card: impression at half visible, dwell while it stays so. Returns
 * unwatch(). `onExit(ms, total)` fires each time the card scrolls out of view, with
 * the ms of that look and the total of every look at it this page load, so a
 * surface like the deck can turn "looked briefly, then moved on" into a pass.
 */
export function watchCard(el, { eventId, surface, position, onExit }) {
  if (!el || typeof IntersectionObserver === 'undefined') return () => {}
  listen()
  observer ??= new IntersectionObserver(
    (entries) => entries.forEach((entry) => {
      const card = watched.get(entry.target)
      if (card) seen(card, entry.intersectionRatio >= 0.5)
    }),
    { threshold: [0, 0.5, 1] },
  )
  const card = { eventId, surface, position, clock: new DwellClock(), visible: false, onExit }
  watched.set(el, card)
  observer.observe(el)
  return () => {
    observer.unobserve(el)
    sendDwell(card)
    watched.delete(el)
  }
}

/** React wrapper around watchCard for a tile or deck card. `onExit` may change
 *  between renders without re-registering (it is read through a ref). Like every
 *  watched card, it stops counting while a dialog is open over the page; `disabled`
 *  stops watching altogether (a surface that sends no implicit signals). */
export function useCardSignals(ref, { eventId, surface, position, onExit, disabled = false }) {
  const exitRef = useRef(onExit)
  exitRef.current = onExit
  useEffect(() => {
    if (disabled || !ref.current) return undefined
    return watchCard(ref.current, { eventId, surface, position, onExit: (...args) => exitRef.current?.(...args) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ref, eventId, surface, position, disabled])
}

/** Testing only: drop everything queued or watched. */
export function _reset() {
  if (flushTimer) clearTimeout(flushTimer)
  flushTimer = null
  queue = []
  watched.clear()
  impressed.clear()
  looked.clear()
  covered = false
}

// USE_MOCK re-exported checks nothing here: the mock's postSignals records to
// localStorage, so signals behave the same offline. Kept for pages that care.
export { USE_MOCK }
