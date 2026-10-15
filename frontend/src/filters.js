// Narrowing Discover down: keyword search (?q=), types (?types=a,b) and tags (?tags=a,b).
// Pure functions; Discover applies them to the feed it already has, so filtering needs no
// backend call.
//
// A *type* is the event's main kind, `category` in the API: academic, career, social or
// other. A *tag* is one of the many finer labels from the extractor's vocabulary (ai,
// exhibition, free-food). The UI keeps the two words distinct.
import { prettySourceId, prettyTag } from './format.js'

// Lowercase, without accents, so "cafe" finds "Café".
const fold = (text) =>
  text
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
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

// --- Tags ------------------------------------------------------------------------------

// Said by the date line or the Multi-day page already; not worth filtering by.
const UNFILTERABLE = new Set(['multi-day', 'all-day'])

/** ?tags=ai,free-food -> ['ai', 'free-food']. */
export const parseTags = (value) => (value ?? '').split(',').map((t) => t.trim()).filter(Boolean)

/** True when the event has any of the tags. No tags matches everything. */
export function matchesTags(event, tags) {
  if (tags.length === 0) return true
  const own = event.tags ?? []
  return tags.some((tag) => own.includes(tag))
}

/** Every tag in the events, the most common first: [{ tag, count }]. */
export function tagCounts(events) {
  const counts = new Map()
  for (const event of events) {
    for (const tag of event.tags ?? []) {
      if (!UNFILTERABLE.has(tag)) counts.set(tag, (counts.get(tag) ?? 0) + 1)
    }
  }
  return [...counts]
    .map(([tag, count]) => ({ tag, count }))
    .sort((a, b) => b.count - a.count || a.tag.localeCompare(b.tag))
}

// How much each signal says about what the user likes.
const WEIGHT = { going: 3, interested: 2, liked: 2 }

/**
 * Tags the user might want, for the tag menu: { tags, personal }.
 * Personal when the user has saved or hearted events: the tags of those, weighted by how
 * strong the signal was (Must go counts most). Otherwise, or to fill up to `limit`, the
 * most common tags in the feed. Tags already selected are left out.
 */
export function recommendedTags(events, selected = [], limit = 8) {
  const scores = new Map()
  for (const event of events) {
    const weight = (WEIGHT[event.rsvp_status] ?? 0) + (event.liked ? WEIGHT.liked : 0)
    if (!weight) continue
    for (const tag of event.tags ?? []) {
      if (!UNFILTERABLE.has(tag)) scores.set(tag, (scores.get(tag) ?? 0) + weight)
    }
  }
  const personal = [...scores]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([tag]) => tag)
    .filter((tag) => !selected.includes(tag))
  const popular = tagCounts(events)
    .map(({ tag }) => tag)
    .filter((tag) => !selected.includes(tag) && !personal.includes(tag))
  return { tags: [...personal, ...popular].slice(0, limit), personal: personal.length > 0 }
}

/**
 * Tags matching what is typed, for the type-ahead: those whose name starts with it
 * first, then those containing it, the most common first within each. Hyphens and
 * spaces are the same ("free f" finds free-food).
 */
export function suggestTags(counts, typed, selected = [], limit = 8) {
  const needle = fold(typed).trim().replace(/[\s-]+/g, ' ')
  if (!needle) return []
  const name = (tag) => fold(prettyTag(tag))
  const open = counts.filter(({ tag }) => !selected.includes(tag))
  const starts = open.filter(({ tag }) => name(tag).startsWith(needle) || name(tag).includes(` ${needle}`))
  const contains = open.filter(({ tag }) => !starts.some((s) => s.tag === tag) && name(tag).includes(needle))
  return [...starts, ...contains].slice(0, limit)
}

// --- Types -----------------------------------------------------------------------------

/** Every type, in the order the Type menu lists them. */
export const TYPES = ['academic', 'career', 'social', 'other']

/** The event's type; an event without a category counts as other, as its thumbnail does. */
export const typeOf = (event) => (TYPES.includes(event.category) ? event.category : 'other')

/** 'career' -> 'Career'. */
export const prettyType = (type) => type[0].toUpperCase() + type.slice(1)

/** How many events of each type: { academic: 3, career: 8, ... }. */
export function typeCounts(events) {
  const counts = Object.fromEntries(TYPES.map((type) => [type, 0]))
  for (const event of events) counts[typeOf(event)] += 1
  return counts
}

/** True when the event is one of the types. No types matches everything. */
export function matchesTypes(event, types) {
  return types.length === 0 || types.includes(typeOf(event))
}

// --- All together ----------------------------------------------------------------------

/** The filters as Discover keeps them in the URL. */
export const NO_FILTERS = { q: '', types: [], tags: [] }

/** True when the event passes every filter: the search, the types and the tags. */
export function matchesFilters(event, filters) {
  return matchesQuery(event, filters.q) && matchesTypes(event, filters.types) && matchesTags(event, filters.tags)
}

/** True when any filter is set. */
export const isFiltering = (filters) => filters.q.trim() !== '' || filters.types.length > 0 || filters.tags.length > 0
