// A page's list of events, remembered between pages for this session: switching tabs
// shows the last list at once, inside the page transition, and quietly swaps in the
// fresh response when it arrives. Without it every tab switch showed "Loading…" and
// the list popped in after the animation.
//
// Lists are kept per signed-in user (by token) and per key ('feed', ...), in memory
// only: a reload starts from the backend. Every list, on screen or only remembered,
// follows the decisions published on the event bus (eventBus.js), so a heart or an RSVP
// made anywhere shows everywhere at once.
import { useEffect, useState } from 'react'
import api from './api.js'
import { getToken } from './auth.js'
import { applyEventChange, loadWithChanges, subscribeEventChanges } from './eventBus.js'
import { withViewTransition } from './motion.js'

const remembered = new Map()
const showing = new Map() // slot -> how many mounted lists show it; they apply changes themselves
const slot = (key) => `${getToken()} ${key}`

// Not for me keeps an event on screen (with Undo) only while the user stays on the page
// where they said it, so a list shown again starts without the events marked meanwhile.
const withoutDismissed = (list) => (Array.isArray(list) ? list.filter((e) => !e.dismissed) : list)

// Decisions made while a list is remembered but not on screen: applied here, so the next
// visit shows them at once. Only this user's lists; another account's are not theirs.
subscribeEventChanges((change) => {
  const mine = `${getToken()} `
  for (const [key, list] of remembered) {
    if (!key.startsWith(mine) || showing.has(key)) continue
    const next = applyEventChange(list, change)
    if (next !== list) remembered.set(key, next)
  }
})

/**
 * The 'feed' list's loader: GET /feed (the ranked feed), resolved to its events. Discover
 * and Catalog share that list, so both load it with this one function and the slot is
 * always an array. A decision published while the request is out is applied to what it
 * returns (eventBus.loadWithChanges).
 */
export function loadFeed() {
  return loadWithChanges(() => api.getFeed().then((page) => page.events))
}

/**
 * { events, error, refreshFailed, retrying, reload, replaceEvent, setList } for `load()`,
 * a promise of an array. `events` is null only on the first visit, until the response
 * arrives. `error` is the last load's failure (null once one succeeds); `refreshFailed`
 * is true when that failure came over a list remembered from earlier, which stays on
 * screen: show components/RefreshNotice.jsx then ("Couldn't refresh · Retry"), so the
 * user knows the list may be out of date. reload() loads again (`retrying` meanwhile).
 * replaceEvent(id, next) swaps in an updated event, or removes it when next is null.
 * setList(next) replaces the whole list (an array or an updater): the deck uses it
 * to let the server's fresh ranking rearrange the cards the user has not reached.
 */
export function useEventList(key, load) {
  const [events, setEventsState] = useState(() => withoutDismissed(remembered.get(slot(key))) ?? null)
  const [error, setError] = useState(null)
  const [attempt, setAttempt] = useState(0) // reload() counts up, which loads again
  const [retrying, setRetrying] = useState(false)

  function setEvents(update) {
    setEventsState((list) => {
      const next = typeof update === 'function' ? update(list) : update
      remembered.set(slot(key), next)
      return next
    })
  }

  useEffect(() => {
    let live = true
    loadWithChanges(load)
      .then((list) => {
        if (!live) return
        setEvents(list)
        setError(null)
      })
      .catch((err) => live && setError(err.message))
      .finally(() => live && setRetrying(false))
    return () => {
      live = false
    }
    // Load once per visit to the page (and per reload()); `load` is a new function on
    // every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt])

  function reload() {
    setRetrying(true)
    setAttempt((n) => n + 1)
  }

  // On screen, this list applies published decisions to itself (and so to what it
  // remembers); the subscription above skips it meanwhile.
  useEffect(() => {
    const here = slot(key)
    showing.set(here, (showing.get(here) ?? 0) + 1)
    const stop = subscribeEventChanges((change) => {
      setEventsState((list) => {
        const next = applyEventChange(list, change)
        if (next !== list) remembered.set(here, next)
        return next
      })
    })
    return () => {
      stop()
      const count = (showing.get(here) ?? 1) - 1
      if (count > 0) showing.set(here, count)
      else showing.delete(here)
    }
  }, [key])

  // Events marked Not for me stay on screen (with Undo) while the user is here, and are
  // gone the next time this list is shown.
  useEffect(
    () => () => {
      const list = remembered.get(slot(key))
      if (list) remembered.set(slot(key), withoutDismissed(list))
    },
    [key],
  )

  // An update in place (a status, the heart) animates on its own, without a whole-page
  // transition; a removal glides the tiles after it up.
  function replaceEvent(id, next) {
    if (next) setEvents((list) => list.map((e) => (e.id === id ? next : e)))
    else withViewTransition(() => setEvents((list) => list.filter((e) => e.id !== id)))
  }

  const refreshFailed = Boolean(error) && Array.isArray(events)
  return { events, error, refreshFailed, retrying, reload, replaceEvent, setList: setEvents }
}
