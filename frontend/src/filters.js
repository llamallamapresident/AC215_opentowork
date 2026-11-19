// Catalog's filters: one state for the list and the map, kept in the URL (useFilters.js),
// built on the taxonomy (contracts/taxonomy.json) rather than the extractor's free tags.
// Pure functions: Catalog applies them to the whole feed it already has, so filtering
// needs no backend call, and the counts beside each choice are exact.
//
// Groups, and their URL parameters (absent = the default):
//   q         the search: every word must start a word of the event (word-prefix);
//             searchRank orders the matches, whole words in the title first
//   when      today | tomorrow | weekend | week | 2weeks (default) | month | any | YYYY-MM-DD
//   types     categories (the event's primary category, what its tile shows)
//   time      morning, afternoon, evening, weekend
//   format    in-person, virtual, hybrid
//   access    free, walk-in, open-to-public, registration-required, ticketed, harvard-id-required
//   perks     food-provided
//   audience  undergrads, grad-students, faculty-staff, alumni, families-kids
//   src       source ids
//   match     good | top (the recommender's tiers; ignored until the user has any)
//   saved     1: only events the user is going to, said Maybe to, or hearted
// OR within a group, AND across groups, as the backend's /feed filters. A date window
// starts at the start of a day, and an event is in it when any part of its span is.
import taxonomy from '../../contracts/taxonomy.json'
import { categoryLabel, dayKey, eventPlace, eventSpan, isMultiDay, prettyTag, sourceLabel, startOfDay, tagLabel } from './format.js'

// --- The choices -------------------------------------------------------------------

export const WHEN_PRESETS = Object.freeze([
  { value: 'today', label: 'Today' },
  { value: 'tomorrow', label: 'Tomorrow' },
  { value: 'weekend', label: 'This weekend' },
  { value: 'week', label: 'Next 7 days' },
  { value: '2weeks', label: 'Next 2 weeks' },
  { value: 'month', label: 'Next 30 days' },
  { value: 'any', label: 'Any date' },
])
export const DEFAULT_WHEN = '2weeks'

/** The categories, in the taxonomy's order (Other last). */
export const CATEGORY_OPTIONS = Object.freeze(taxonomy.categories.map((category) => category.slug))
export const TIME_OPTIONS = Object.freeze(['morning', 'afternoon', 'evening', 'weekend'])
export const FORMAT_OPTIONS = Object.freeze(['in-person', 'virtual', 'hybrid'])
export const ACCESS_OPTIONS = Object.freeze(['free', 'walk-in', 'open-to-public', 'registration-required', 'ticketed', 'harvard-id-required'])
export const PERK_OPTIONS = Object.freeze(['food-provided'])
export const AUDIENCE_OPTIONS = Object.freeze(['undergrads', 'grad-students', 'faculty-staff', 'alumni', 'families-kids'])
export const MATCH_OPTIONS = Object.freeze(['all', 'good', 'top'])
export const MATCH_LABELS = Object.freeze({ all: 'All', good: 'Good matches', top: 'Top picks' })
/** A card's tier as a badge: only the two that say something. */
export const TIER_BADGES = Object.freeze({ top: 'Top pick', good: 'Good match' })
/** What a match means, in one sentence: the sheet's Match section, the badges' and the
 *  Top picks chip's tooltips. */
export const MATCH_MEANING = 'How well an event fits your taste, from your profile and the events you’ve hearted, passed on or opened.'
export const TIER_TITLES = Object.freeze({
  top: 'Top pick: one of your strongest matches, from your profile and the events you’ve hearted, passed on or opened',
  good: 'Good match: close to what you like, from your profile and the events you’ve hearted, passed on or opened',
})

/** The groups that are lists of values in the URL, and the values each accepts (src is
 *  open: any source id). */
export const LIST_GROUPS = Object.freeze({
  types: CATEGORY_OPTIONS,
  time: TIME_OPTIONS,
  format: FORMAT_OPTIONS,
  access: ACCESS_OPTIONS,
  perks: PERK_OPTIONS,
  audience: AUDIENCE_OPTIONS,
  src: null,
})

export const DEFAULT_FILTERS = Object.freeze({
  q: '',
  when: DEFAULT_WHEN,
  types: Object.freeze([]),
  time: Object.freeze([]),
  format: Object.freeze([]),
  access: Object.freeze([]),
  perks: Object.freeze([]),
  audience: Object.freeze([]),
  src: Object.freeze([]),
  match: 'all',
  saved: false,
})
export const DEFAULT_SORT = 'date' // or 'match', "For you"
export const DEFAULT_VIEW = 'list' // or 'map'

// --- The URL -----------------------------------------------------------------------

const DATE = /^\d{4}-\d{2}-\d{2}$/
const SOURCE_ID = /^[a-z0-9_]{1,64}$/
// Earlier Catalogs' parameters: ignored when read, dropped on the next write.
const LEGACY_KEYS = ['tags', 'hide_types', 'hide_tags']

/** A real calendar day, 'YYYY-MM-DD' (not 2026-02-30). */
export function isDayKey(value) {
  if (!DATE.test(value ?? '')) return false
  const [y, m, d] = value.split('-').map(Number)
  const date = new Date(y, m - 1, d)
  return date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d
}

const isWhen = (value) => WHEN_PRESETS.some((preset) => preset.value === value) || isDayKey(value)

/** 'arts,career,arts,nope' -> ['arts', 'career'] for a group that knows its values. */
function parseList(text, allowed) {
  const seen = []
  for (const raw of (text ?? '').split(',')) {
    const value = raw.trim()
    if (!value || seen.includes(value)) continue
    if (allowed ? allowed.includes(value) : SOURCE_ID.test(value)) seen.push(value)
  }
  return seen
}

/** URLSearchParams -> { filters, sort, view }. Absent or unreadable values are defaults. */
export function readParams(params) {
  const filters = {
    q: params.get('q') ?? '',
    when: isWhen(params.get('when')) ? params.get('when') : DEFAULT_WHEN,
    match: ['good', 'top'].includes(params.get('match')) ? params.get('match') : 'all',
    saved: params.get('saved') === '1',
  }
  for (const [group, allowed] of Object.entries(LIST_GROUPS)) filters[group] = parseList(params.get(group), allowed)
  return {
    filters,
    sort: params.get('sort') === 'match' ? 'match' : DEFAULT_SORT,
    view: params.get('view') === 'map' ? 'map' : DEFAULT_VIEW,
  }
}

/**
 * Writes `changes` ({ filters?: partial filters, sort?, view? }) into `params` (changed in
 * place and returned). A value equal to its default leaves the URL, so a bare /catalog is
 * always the defaults and the URL only says what differs. Other keys (event) stay.
 */
export function writeParams(params, { filters = {}, sort, view } = {}) {
  for (const key of LEGACY_KEYS) params.delete(key)
  const set = (key, value, isDefault) => (isDefault ? params.delete(key) : params.set(key, value))
  for (const [key, value] of Object.entries(filters)) {
    if (key === 'q') set('q', value, !String(value ?? '').trim())
    else if (key === 'when') set('when', value, !isWhen(value) || value === DEFAULT_WHEN)
    else if (key === 'match') set('match', value, !['good', 'top'].includes(value))
    else if (key === 'saved') set('saved', '1', !value)
    else if (key in LIST_GROUPS) set(key, (value ?? []).join(','), !value?.length)
  }
  if (sort !== undefined) set('sort', 'match', sort !== 'match')
  if (view !== undefined) set('view', 'map', view !== 'map')
  return params
}

/** True when nothing differs from the defaults (the search included). */
export function isDefault(filters) {
  return (
    !filters.q.trim() &&
    filters.when === DEFAULT_WHEN &&
    filters.match === 'all' &&
    !filters.saved &&
    Object.keys(LIST_GROUPS).every((group) => filters[group].length === 0)
  )
}

/** How many choices differ from the defaults, for the Filters button's badge: one for a
 *  date window, the match ladder and Saved, one per picked value. The search has its box. */
export function filterCount(filters) {
  return (
    (filters.when !== DEFAULT_WHEN ? 1 : 0) +
    (filters.match !== 'all' ? 1 : 0) +
    (filters.saved ? 1 : 0) +
    Object.keys(LIST_GROUPS).reduce((sum, group) => sum + filters[group].length, 0)
  )
}

/** The list with `value` added, or taken out when it is already there. */
export const toggleValue = (list, value) => (list.includes(value) ? list.filter((v) => v !== value) : [...list, value])

// --- When ---------------------------------------------------------------------------

const addDays = (date, days) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days)

/** { from, to } (Dates, `to` exclusive) for a `when` value; both null for any date. */
export function whenWindow(when, now = new Date()) {
  const today = startOfDay(now)
  if (isDayKey(when)) {
    const [y, m, d] = when.split('-').map(Number)
    const from = new Date(y, m - 1, d)
    return { from, to: addDays(from, 1) }
  }
  switch (when) {
    case 'today':
      return { from: today, to: addDays(today, 1) }
    case 'tomorrow':
      return { from: addDays(today, 1), to: addDays(today, 2) }
    case 'weekend': {
      // Saturday and Sunday: the coming ones, or the rest of this one.
      const day = today.getDay()
      const from = day === 6 || day === 0 ? today : addDays(today, 6 - day)
      return { from, to: addDays(today, day === 0 ? 1 : day === 6 ? 2 : 8 - day) }
    }
    case 'week':
      return { from: today, to: addDays(today, 7) }
    case 'month':
      return { from: today, to: addDays(today, 30) }
    case 'any':
      return { from: null, to: null }
    default: // 2weeks
      return { from: today, to: addDays(today, 14) }
  }
}

/** "Sat Nov 21": a day, short, in the viewer's locale order without its commas. */
export function shortDayName(date) {
  return new Intl.DateTimeFormat(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
    .formatToParts(date)
    .filter((part) => part.type !== 'literal')
    .map((part) => part.value)
    .join(' ')
}

const dateOf = (key) => {
  const [y, m, d] = key.split('-').map(Number)
  return new Date(y, m - 1, d)
}

/** The When control's words: "Next 2 weeks", "This weekend", "Sat Nov 21". */
export function whenLabel(when) {
  if (isDayKey(when)) return shortDayName(dateOf(when))
  return WHEN_PRESETS.find((preset) => preset.value === when)?.label ?? 'Next 2 weeks'
}

/** The window inside a sentence: "in the next 2 weeks", "today", "this weekend", "on Sat
 *  Nov 21"; '' for any date. */
export function whenPhrase(when) {
  if (isDayKey(when)) return `on ${shortDayName(dateOf(when))}`
  return (
    {
      today: 'today',
      tomorrow: 'tomorrow',
      weekend: 'this weekend',
      week: 'in the next 7 days',
      '2weeks': 'in the next 2 weeks',
      month: 'in the next 30 days',
    }[when] ?? ''
  )
}

/** True when any part of the event's span falls in the window. */
export function inWindow(event, { from, to }) {
  if (!from && !to) return true
  const span = eventSpan(event)
  return (!to || span.start < to) && (!from || span.last >= from)
}

/** Events on during [today, today + days), multi-day ones included while they last;
 *  every event when `days` is null. */
export function onDuring(events, days, now = new Date()) {
  if (days == null) return events
  const from = startOfDay(now)
  return events.filter((event) => inWindow(event, { from, to: addDays(from, days) }))
}

// --- Search -------------------------------------------------------------------------

// Lowercase, without accents, so "cafe" finds "Café".
const fold = (text) =>
  String(text)
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()

/** Text -> its words: letters and digits, folded. "Pre-K & AI/ML" -> ['pre', 'k', 'ai', 'ml']. */
const words = (text) => fold(text ?? '').split(/[^\p{L}\p{N}]+/u).filter(Boolean)

/** The words of a query: `"  AI  workshop "` -> ['ai', 'workshop']. */
export const queryWords = (query) => words(query)

// Every word an event can be found by, computed once per event object (a decision makes a
// new object, so a stale entry is never read).
const searchCache = new WeakMap()

/** The words of everything a search can match in an event: title, description, place,
 *  organizer (the source's name), its taxonomy labels, and the extractor's tags and the
 *  classifier's keywords, which name its topics. */
export function searchWords(event) {
  let found = searchCache.get(event)
  if (found) return found
  const tags = event.tags ?? []
  const labels = [
    event.category && categoryLabel(event.category),
    ...(event.categories ?? []).map(categoryLabel),
    ...[...(event.subcategories ?? []), ...(event.general_tags ?? [])].map(tagLabel),
    ...tags.map(prettyTag),
    ...(event.keywords ?? []),
  ]
  found = [
    ...new Set(
      words(
        [event.title, event.description, event.location_name, event.location_address, event.organizer, sourceLabel(event.source_id), ...labels]
          .filter(Boolean)
          .join('\n'),
      ),
    ),
  ]
  searchCache.set(event, found)
  return found
}

const hasPrefix = (list, word) => list.some((w) => w.startsWith(word))

/**
 * True when every word of the query starts a word of the event, in any order: "work"
 * finds "workshop" and "ai" finds "AI" but not "said". An empty query matches everything.
 */
export function matchesQuery(event, query) {
  const wanted = queryWords(query)
  if (wanted.length === 0) return true
  const own = searchWords(event)
  return wanted.every((word) => hasPrefix(own, word))
}

// A word of the query found whole: the word itself, or its plural ("organ" in "organs").
const hasWhole = (list, word) => list.some((w) => w === word || w === `${word}s` || w === `${word}es`)

/**
 * How well an event answers a search, for ordering the matches (lower first): 0 when
 * every word of the query is a whole word of the title ("organ" in "Midday Organ
 * Recital"), 1 when every word is whole somewhere else (the description, the place, a
 * tag), 2 when some word only starts a longer one ("organ" in "organization"). A
 * word-prefix search finds as the user types; this puts what they meant first.
 */
export function searchRank(event, query) {
  const wanted = queryWords(query)
  if (wanted.length === 0) return 0
  const title = words(event.title)
  if (wanted.every((word) => hasWhole(title, word))) return 0
  const own = searchWords(event)
  return wanted.every((word) => hasWhole(own, word)) ? 1 : 2
}

/** `events` (already in their sort's order) with the best answers to `query` first:
 *  by searchRank, keeping the given order within each rank. Unchanged without a query. */
export function bySearchRank(events, query) {
  if (queryWords(query).length === 0) return events
  return events
    .map((event, i) => ({ event, i, rank: searchRank(event, query) }))
    .sort((a, b) => a.rank - b.rank || a.i - b.i)
    .map((entry) => entry.event)
}

// --- What an event is ----------------------------------------------------------------

/** The event's type: its primary category, or other. */
export const typeOf = (event) => (CATEGORY_OPTIONS.includes(event.category) ? event.category : 'other')

const generalTags = (event) => event.general_tags ?? []

/**
 * When an event happens, as the time-of-day values: its timing tags. Events tagged
 * before morning and afternoon existed carry only `evening`, or nothing, so an untagged
 * timed event is read off its own clock with tagging.timing_tags's cuts (in the viewer's
 * time zone). All-day and multi-day events have no time of day.
 */
export function eventTimes(event) {
  const tags = generalTags(event)
  const own = TIME_OPTIONS.filter((slug) => tags.includes(slug))
  if (own.some((slug) => slug !== 'weekend') || tags.includes('all-day') || tags.includes('multi-day')) return own
  const span = eventSpan(event)
  if (span.allDay || span.multiDay) return own
  const hour = span.start.getHours()
  const day = span.start.getDay()
  const derived = [hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening']
  if (day === 0 || day === 6) derived.push('weekend')
  return [...new Set([...own, ...derived])]
}

/** In person, virtual or hybrid: its format tags, else what its place says. */
export function eventFormats(event) {
  const own = FORMAT_OPTIONS.filter((slug) => generalTags(event).includes(slug))
  if (own.length > 0) return own
  const place = eventPlace(event)
  if (!place) return []
  return [place.online ? 'virtual' : 'in-person']
}

/** True when the user is going, said Maybe, or hearted it. */
export const isSaved = (event) => event.rsvp_status === 'going' || event.rsvp_status === 'interested' || Boolean(event.liked)

/** True once the recommender has tiers for this user: the ranked feed sends `match` on
 *  every card for a personalized user and on none otherwise. */
export const isPersonalized = (events) => Boolean(events?.some((event) => event.match != null))

// --- Matching -----------------------------------------------------------------------

/** What every check needs besides the filters: the window and whether tiers count. */
export function filterContext(filters, { now = new Date(), personalized = false } = {}) {
  return { window: whenWindow(filters.when, now), personalized }
}

const anyOf = (wanted, own) => wanted.length === 0 || wanted.some((value) => own.includes(value))

// One check per group, in a fixed order (the contextual counts leave one out at a time).
const CHECKS = {
  q: (event, f) => matchesQuery(event, f.q),
  when: (event, f, ctx) => inWindow(event, ctx.window),
  types: (event, f) => f.types.length === 0 || f.types.includes(typeOf(event)),
  time: (event, f) => anyOf(f.time, eventTimes(event)),
  format: (event, f) => anyOf(f.format, eventFormats(event)),
  access: (event, f) => anyOf(f.access, generalTags(event)),
  perks: (event, f) => anyOf(f.perks, generalTags(event)),
  audience: (event, f) => anyOf(f.audience, generalTags(event)),
  src: (event, f) => f.src.length === 0 || f.src.includes(event.source_id),
  match: (event, f, ctx) =>
    !ctx.personalized || f.match === 'all' || event.match === 'top' || (f.match === 'good' && event.match === 'good'),
  saved: (event, f) => !f.saved || isSaved(event),
}
export const GROUPS = Object.freeze(Object.keys(CHECKS))

/** True when the event passes every group but those in `except`. */
export function matchesFilters(event, filters, ctx = filterContext(filters), except = []) {
  return GROUPS.every((group) => except.includes(group) || CHECKS[group](event, filters, ctx))
}

/** The events that pass every filter. */
export function applyFilters(events, filters, ctx = filterContext(filters)) {
  return (events ?? []).filter((event) => matchesFilters(event, filters, ctx))
}

// The values an event has in a group, for counting.
const VALUES = {
  types: (event) => [typeOf(event)],
  time: eventTimes,
  format: eventFormats,
  access: (event) => generalTags(event).filter((slug) => ACCESS_OPTIONS.includes(slug)),
  perks: (event) => generalTags(event).filter((slug) => PERK_OPTIONS.includes(slug)),
  audience: (event) => generalTags(event).filter((slug) => AUDIENCE_OPTIONS.includes(slug)),
  src: (event) => (event.source_id ? [event.source_id] : []),
}

/**
 * The counts beside every choice, each with all the other groups applied, so a chip never
 * promises more than picking it gives: { total, when: {today: n, ...}, match: {all, good,
 * top}, types: {arts: n, ...}, time, format, access, perks, audience, src }. `when`
 * counts each preset's window; `total` is what the filters give as they are.
 */
export function contextualCounts(events, filters, { now = new Date(), personalized = false } = {}) {
  const ctx = filterContext(filters, { now, personalized })
  const counts = { total: 0, when: {}, match: { all: 0, good: 0, top: 0 } }
  for (const group of Object.keys(VALUES)) counts[group] = {}
  const windows = WHEN_PRESETS.map((preset) => [preset.value, whenWindow(preset.value, now)])
  for (const preset of WHEN_PRESETS) counts.when[preset.value] = 0

  for (const event of events ?? []) {
    const pass = {}
    let failed = 0
    let failedGroup = null
    for (const group of GROUPS) {
      pass[group] = CHECKS[group](event, filters, ctx)
      if (!pass[group]) {
        failed += 1
        failedGroup = group
      }
    }
    if (failed === 0) counts.total += 1
    // Only events failing at most one group can count anywhere: for a group's choices,
    // that group is the one left out.
    if (failed > 1) continue
    const others = (group) => failed === 0 || failedGroup === group
    if (others('when')) {
      for (const [value, window] of windows) if (inWindow(event, window)) counts.when[value] += 1
    }
    if (others('match')) {
      counts.match.all += 1
      if (event.match === 'top' || event.match === 'good') counts.match.good += 1
      if (event.match === 'top') counts.match.top += 1
    }
    for (const [group, valuesOf] of Object.entries(VALUES)) {
      if (!others(group)) continue
      for (const value of new Set(valuesOf(event))) counts[group][value] = (counts[group][value] ?? 0) + 1
    }
  }
  return counts
}

// --- Catalog's lists ----------------------------------------------------------------

export const MATCH_RANK = Object.freeze({ top: 0, good: 1, fair: 2, low: 3 })
const startOf = (event) => new Date(event.start_time).getTime()

/** For you: by tier (top, good, fair, low), then score, then soonest, then id. Array
 *  order is never trusted (Discover's retune rearranges the shared list). */
export function forYouOrder(events) {
  const tier = (event) => MATCH_RANK[event.match] ?? MATCH_RANK.fair
  const score = (event) => (Number.isFinite(event.score) ? event.score : -Infinity)
  return [...events].sort((a, b) => tier(a) - tier(b) || score(b) - score(a) || startOf(a) - startOf(b) || a.id - b.id)
}

/** For you's sections, in order: each tier under a heading that says what it means, so
 *  the sort explains the badges on its tiles. */
export const TIER_SECTIONS = Object.freeze([
  { key: 'top', title: 'Top picks', subtitle: 'Your strongest matches' },
  { key: 'good', title: 'Good matches', subtitle: 'Close to what you like' },
  { key: 'fair', title: 'Other events', subtitle: null },
  { key: 'low', title: 'Less your thing', subtitle: 'From your taste so far' },
])

/** Events already in For you order, cut into their tiers' sections (empty ones left
 *  out): [{ key, title, subtitle, events }]. An event without a tier counts as fair. */
export function groupByTier(events) {
  const sections = TIER_SECTIONS.map((section) => ({ ...section, events: [] }))
  for (const event of events) sections[MATCH_RANK[event.match] ?? MATCH_RANK.fair].events.push(event)
  return sections.filter((section) => section.events.length > 0)
}

/** Date order: soonest first, then id. */
export const dateOrder = (events) => [...events].sort((a, b) => startOf(a) - startOf(b) || a.id - b.id)

/**
 * Everything Catalog shows for the filters: `matches` (every event that passes, for the
 * map and the counts), split into `tiles` and `multiDay` (the strip above the list), plus
 * what the date window alone hides: `hidden.count` events that pass every other filter,
 * and `hidden.after`, the window's last day when every one of them comes after it (else
 * null: some are before a picked day).
 */
export function catalogView(events, filters, { now = new Date(), personalized = false } = {}) {
  const ctx = filterContext(filters, { now, personalized })
  const matches = []
  let hiddenCount = 0
  let allAfter = true
  for (const event of events ?? []) {
    if (!matchesFilters(event, filters, ctx, ['when'])) continue
    if (inWindow(event, ctx.window)) matches.push(event)
    else {
      hiddenCount += 1
      if (!ctx.window.to || eventSpan(event).start < ctx.window.to) allAfter = false
    }
  }
  const after = hiddenCount > 0 && allAfter && ctx.window.to ? new Date(ctx.window.to.getTime() - 1) : null
  return {
    matches,
    tiles: matches.filter((event) => !isMultiDay(event)),
    multiDay: matches.filter(isMultiDay),
    hidden: { count: hiddenCount, after: after && startOfDay(after) },
  }
}

/** How many of `events` start on each day: Map('2026-11-21' -> n). Days already past
 *  count toward today. */
export function startsPerDay(events, now = new Date()) {
  const today = dayKey(now)
  const counts = new Map()
  for (const event of events) {
    const day = dayKey(new Date(event.start_time))
    const key = day < today ? today : day
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  return counts
}

// A span longer than this counts only its first year of days (an exhibition "through 2028").
const MAX_COUNTED_DAYS = 366

/**
 * How many of `events` are on each day from today: Map('2026-11-21' -> n), for the
 * calendar. The same rule as the date presets and the list (inWindow): an event counts on
 * every day any part of it falls on, so an exhibition counts on each day it is open, and
 * the calendar's number for a day is what picking that day shows.
 */
export function eventsPerDay(events, now = new Date()) {
  const today = startOfDay(now)
  const counts = new Map()
  for (const event of events) {
    const span = eventSpan(event)
    const first = span.start < today ? today : startOfDay(span.start)
    const last = startOfDay(span.last)
    for (let day = first, n = 0; day <= last && n < MAX_COUNTED_DAYS; day = addDays(day, 1), n += 1) {
      const key = dayKey(day)
      counts.set(key, (counts.get(key) ?? 0) + 1)
    }
  }
  return counts
}

// --- The chips ----------------------------------------------------------------------

/**
 * The quick chips, one tap each: `on(filters)`, and `toggle(filters)` -> the changes.
 * `personal`: shown only once the user has match tiers.
 */
export const QUICK_CHIPS = Object.freeze([
  { key: 'top', label: 'Top picks', title: TIER_TITLES.top, personal: true, on: (f) => f.match === 'top', toggle: (f) => ({ match: f.match === 'top' ? 'all' : 'top' }) },
  { key: 'free', label: 'Free', on: (f) => f.access.includes('free'), toggle: (f) => ({ access: toggleValue(f.access, 'free') }) },
  { key: 'food', label: 'Food provided', on: (f) => f.perks.includes('food-provided'), toggle: (f) => ({ perks: toggleValue(f.perks, 'food-provided') }) },
  { key: 'in-person', label: 'In person', on: (f) => f.format.includes('in-person'), toggle: (f) => ({ format: toggleValue(f.format, 'in-person') }) },
  { key: 'evening', label: 'Evenings', on: (f) => f.time.includes('evening'), toggle: (f) => ({ time: toggleValue(f.time, 'evening') }) },
  { key: 'weekend', label: 'This weekend', on: (f) => f.when === 'weekend', toggle: (f) => ({ when: f.when === 'weekend' ? DEFAULT_WHEN : 'weekend' }) },
  { key: 'saved', label: 'Saved', on: (f) => f.saved, toggle: (f) => ({ saved: !f.saved }) },
])

/** The quick chips this user sees. */
export const quickChips = (personalized) => QUICK_CHIPS.filter((chip) => personalized || !chip.personal)

// Values a quick chip already shows, so they get no second chip.
const QUICK_VALUES = { access: ['free'], perks: ['food-provided'], format: ['in-person'], time: ['evening'] }
const TIME_LABELS = { morning: 'Mornings', afternoon: 'Afternoons', evening: 'Evenings', weekend: 'Weekends' }

/** A tag's name on a chip or a filter: the taxonomy's, except that an online-only event
 *  is "Online", as its place, the quiz and the profile say, not "Virtual". */
export function chipLabel(slug) {
  return slug === 'virtual' ? 'Online' : tagLabel(slug)
}

/** A choice's name: a category, a tag, a source, a time of day. */
export function choiceLabel(group, value) {
  if (group === 'types') return categoryLabel(value)
  if (group === 'src') return sourceLabel(value)
  if (group === 'time') return TIME_LABELS[value] ?? tagLabel(value)
  return chipLabel(value)
}

/**
 * The chips for active filters that have no quick chip on screen (the search has its box
 * and the date window its menu): [{ key, label, group, remove: changes }]. The match
 * ladder counts only while the user has tiers.
 */
export function activeChips(filters, personalized) {
  const chips = []
  if (personalized && filters.match === 'good') chips.push({ key: 'match', label: MATCH_LABELS.good, group: 'match', remove: { match: 'all' } })
  for (const group of Object.keys(LIST_GROUPS)) {
    for (const value of filters[group]) {
      if (QUICK_VALUES[group]?.includes(value)) continue
      chips.push({ key: `${group}:${value}`, label: choiceLabel(group, value), group, value, remove: { [group]: filters[group].filter((v) => v !== value) } })
    }
  }
  return chips
}
