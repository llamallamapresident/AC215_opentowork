// Mid-session personalization for the deck: after the user decides on a card, the
// deck quietly refetches the feed and lets the server's new order rearrange the
// cards the user has NOT reached yet. Nothing the user has seen or touched moves —
// the deck never reshuffles under their thumb — so the recommender's learning shows
// up exactly where it can still matter: in what comes next.

/**
 * Rebuild `list` so that the slots after the active card hold the same events in the
 * server's new relative order. Slots are stable: pinned entries (the head up to and
 * including `activeId`, anything in `actedIds`, anything the server no longer
 * returns, and anything the caller marks unmovable via `isPinned`) keep their exact
 * positions and objects; only the remaining slots are refilled, by server rank, each
 * with the server's fresh copy of its event, so a card's reasons, friends and counts
 * match the place it now has.
 *
 * The boundary is found by id in `list` itself, never by an index into some filtered
 * view of it: the deck shows `list` minus decided and multi-day cards, so the same
 * index points at different events in the two.
 *
 * Returns { order, changed }: `changed` is false when every slot kept its event (a
 * fresh copy in the same slot is not a change), so the caller can skip the "tuned"
 * cue; `order` holds the very objects of `list` wherever nothing was refilled.
 */
export function retuneTail(list, serverOrder, activeId, actedIds, isPinned = () => false) {
  const boundary = list.findIndex((e) => e.id === activeId)
  const head = list.slice(0, boundary + 1) // boundary -1 (card gone): empty head, whole list is tail
  const tail = list.slice(boundary + 1)

  const rank = new Map(serverOrder.map((e, i) => [e.id, i]))
  const fresh = new Map(serverOrder.map((e) => [e.id, e]))
  const movable = tail.filter((e) => !actedIds.has(e.id) && rank.has(e.id) && !e.dismissed && !isPinned(e))
  const movableIds = new Set(movable.map((e) => e.id))
  const refill = [...movable].sort((a, b) => rank.get(a.id) - rank.get(b.id)).map((e) => fresh.get(e.id))

  let next = 0
  const newTail = tail.map((e) => (movableIds.has(e.id) ? refill[next++] : e))
  const changed = newTail.some((e, i) => e.id !== tail[i].id)
  return { order: [...head, ...newTail], changed }
}

/**
 * When the deck asks the server again after decisions (Discover's retune): once the user
 * pauses (`quietMs` after the last decision) and, through a steady run of decisions with
 * no such pause, at least every `everyDecisions` decisions or `maxWaitMs` after the first
 * decision not yet retuned, whichever comes first. A debounce alone never fired for
 * someone deciding a card every two seconds, so the cards ahead kept the old order for a
 * whole run of Not for me. Pure: `decided(now)` says how long to wait from `now` (0: at
 * once); `fired()` starts the next run.
 */
export function retuneClock({ quietMs = 2000, maxWaitMs = 5000, everyDecisions = 3 } = {}) {
  let since = null
  let count = 0
  return {
    decided(now) {
      if (since === null) since = now
      count += 1
      if (count >= everyDecisions) return 0
      return Math.max(0, Math.min(quietMs, since + maxWaitMs - now))
    },
    fired() {
      since = null
      count = 0
    },
  }
}

/**
 * A guard for out-of-order responses: `begin()` stamps a request, `isCurrent(stamp)`
 * says whether a response may still apply. A slow refetch that resolves after a newer
 * one started is simply dropped.
 */
export function createLatest() {
  let current = 0
  return {
    begin: () => ++current,
    isCurrent: (stamp) => stamp === current,
  }
}
