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
 * positions; only the remaining slots are refilled, by server rank.
 *
 * Returns { order, changed }: `changed` is false when every slot kept its event,
 * so the caller can skip both the re-render and the "tuned" cue.
 */
export function retuneTail(list, serverOrder, activeId, actedIds, isPinned = () => false) {
  const boundary = list.findIndex((e) => e.id === activeId)
  const head = list.slice(0, boundary + 1) // boundary -1 (card gone): empty head, whole list is tail
  const tail = list.slice(boundary + 1)

  const rank = new Map(serverOrder.map((e, i) => [e.id, i]))
  const movable = tail.filter((e) => !actedIds.has(e.id) && rank.has(e.id) && !e.dismissed && !isPinned(e))
  const movableIds = new Set(movable.map((e) => e.id))
  const refill = [...movable].sort((a, b) => rank.get(a.id) - rank.get(b.id))

  let next = 0
  const newTail = tail.map((e) => (movableIds.has(e.id) ? refill[next++] : e))
  const changed = newTail.some((e, i) => e.id !== tail[i].id)
  return { order: [...head, ...newTail], changed }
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
