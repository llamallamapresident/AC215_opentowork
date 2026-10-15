// Narrowing Discover down: keyword search, in the URL as ?q=. Pure functions; Discover
// applies them to the feed it already has, so searching needs no backend call.
import { prettySourceId, prettyTag } from './format.js'

// Lowercase, without accents, so "cafe" finds "Café".
const fold = (text) =>
  text
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()

/** Everything a search can match in an event, folded into one string. */
function searchText(event) {
  const tags = event.tags ?? []
  return fold(
    [
      event.title,
      event.description,
      event.location_name,
      event.location_address,
      event.organizer ?? prettySourceId(event.source_id),
      event.category,
      ...tags,
      ...tags.map(prettyTag),
    ]
      .filter(Boolean)
      .join('\n'),
  )
}

/** The words of a query: `"  AI  workshop "` -> ['ai', 'workshop']. */
export const queryWords = (query) => fold(query ?? '').split(/\s+/).filter(Boolean)

/**
 * True when every word of the query appears somewhere in the event (title, description,
 * place, organizer, category, tags), in any order. An empty query matches everything.
 */
export function matchesQuery(event, query) {
  const words = queryWords(query)
  if (words.length === 0) return true
  const text = searchText(event)
  return words.every((word) => text.includes(word))
}
