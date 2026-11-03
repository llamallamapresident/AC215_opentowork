// A page's list of events, remembered between pages for this session: switching tabs
// shows the last list at once, inside the page transition, and quietly swaps in the
// fresh response when it arrives. Without it every tab switch showed "Loading…" and
// the list popped in after the animation.
//
// Lists are kept per signed-in user (by token) and per key ('feed', 'mine'), in memory
// only: a reload starts from the backend.
import { useEffect, useState } from 'react'
import { getToken } from './auth.js'
import { withViewTransition } from './motion.js'

const remembered = new Map()
const slot = (key) => `${getToken()} ${key}`

/**
 * { events, error, replaceEvent, setList } for `load()`, a promise of an array.
 * `events` is null only on the first visit, until the response arrives.
 * replaceEvent(id, next) swaps in an updated event, or removes it when next is null.
 * setList(next) replaces the whole list (an array or an updater): the deck uses it
 * to let the server's fresh ranking rearrange the cards the user has not reached.
 */
export function useEventList(key, load) {
  const [events, setEventsState] = useState(() => remembered.get(slot(key)) ?? null)
  const [error, setError] = useState(null)

  function setEvents(update) {
    setEventsState((list) => {
      const next = typeof update === 'function' ? update(list) : update
      remembered.set(slot(key), next)
      return next
    })
  }

  useEffect(() => {
    let live = true
    load()
      .then((list) => live && setEvents(list))
      .catch((err) => live && setError(err.message))
    return () => {
      live = false
    }
    // Load once per visit to the page; `load` is a new function on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  // Events marked Not for me stay on screen (with Undo) while the user is here, and are
  // gone the next time this list is shown.
  useEffect(
    () => () => {
      const list = remembered.get(slot(key))
      if (list) remembered.set(slot(key), list.filter((e) => !e.dismissed))
    },
    [key],
  )

  // An update in place (a status, the heart) animates on its own, without a whole-page
  // transition; a removal glides the tiles after it up.
  function replaceEvent(id, next) {
    if (next) setEvents((list) => list.map((e) => (e.id === id ? next : e)))
    else withViewTransition(() => setEvents((list) => list.filter((e) => e.id !== id)))
  }

  return { events, error, replaceEvent, setList: setEvents }
}
