// Chat's rules, as plain functions (pages/Chat.jsx and components/chat/* draw them). No
// React, no API calls: what one turn sends (POST /ask's AskRequest), how an answer's plan
// becomes filter chips and what removing one sends, the line under them (the backend's
// AskResult.note), how a card names its channel and its category for that plan, how
// many picks get which layout, the two "More" rows, friendly words for every failure,
// and the conversation kept in sessionStorage.
//
// A conversation is a list of entries, oldest first:
//   { id, role: 'user', text }
//   { id, role: 'assistant', question, history, heading?, result }   an answer (AskResult)
//   { id, role: 'assistant', question, history, heading?, pending: true }
//   { id, role: 'assistant', question, history, heading?, error, request }
// An assistant entry keeps the question and the history it was asked with, so removing
// one of its filter chips can ask again with exactly the same turns (replan: false).
import { categoryLabel, sourceLabel, tagLabel } from './format.js'
import { mergeEventChange } from './eventBus.js'

// --- Limits (contracts/openapi.yaml AskRequest) ------------------------------------

export const QUESTION_LIMIT = 500
/** The counter under the composer shows from here on, so it only appears near the limit. */
export const COUNTER_FROM = 400
const HISTORY_ITEMS = 6 // three exchanges
const TURN_TEXT_LIMIT = 600
const SHOWN_LIMIT = 6
/** Entries kept in sessionStorage: enough to scroll back through, small enough to fit. */
const STORED_ENTRIES = 40

// --- Words ---------------------------------------------------------------------------

/** The empty chat's starting points. */
export const SUGGESTIONS = [
  "What's on this weekend?",
  'Free food today',
  'AI or data science talks this week',
  'Something fun tonight',
  'Career events for grad students',
]

/** Where a pick came from (AskPick.via), as the provenance chip says it. "Both" names
 *  the two things it fits: "Fits both" alone left a newcomer asking "both of what?",
 *  most of all on an answer whose other cards were not "For you". */
export const VIA_LABELS = Object.freeze({
  taste: 'For you',
  question: 'Matches your question',
  both: 'For you & your question',
  shown: 'From your last answer',
})

/** The provenance chip's longer word, for its tooltip and screen readers. */
export const VIA_HINTS = Object.freeze({
  taste: 'Picked from your taste: what you like and what you said you want more of',
  question: 'Found by searching events for your question',
  both: 'Fits your question and your taste',
  shown: 'One of the events in the answer before',
})

/** "Popular" needs at least this many people going (assistant.POPULAR_MIN_GOING), the
 *  same bar the backend holds the assistant's own words to. */
export const POPULAR_MIN_GOING = 2

const isPopular = (event) => (event?.going_count ?? 0) >= POPULAR_MIN_GOING

// The taste channel's words when the plan did not go by taste (AskPlan.use_taste false:
// "ignore my profile", "just list what's on") or went by how many are going (popular).
// "For you" over a plain time-ordered list claimed a taste the student had asked to
// leave out (review2 P9).
const COMING_UP = { label: 'Coming up', hint: 'Listed by start time: you asked to leave your taste out' }
const POPULAR = { label: 'Popular', hint: 'Among the events the most people here are going to' }
const POPULAR_BOTH = { label: 'Popular & your question', hint: 'Fits your question, and many people here are going' }

/** A pick's provenance chip for the answer's plan, {label, hint}, or null for none:
 *  VIA_LABELS, except that the taste channel reads "Popular" on a popularity search (only
 *  on an event at least POPULAR_MIN_GOING people are going to) and "Coming up" when the
 *  student asked to leave their taste out; found by both channels then, it is simply a
 *  match. On a search of friends' plans every card is one, and its friends line says
 *  whose, so the taste channel says nothing more ("For you" read as if the card were
 *  picked for the student's taste rather than from a friend's plans). */
export function viaChip(pick, plan) {
  const via = pick?.via
  if (!VIA_LABELS[via]) return null
  if (plan?.friends && via === 'taste') return null
  if (plan?.friends && via === 'both') return { label: VIA_LABELS.question, hint: VIA_HINTS.question }
  if (via === 'taste' || via === 'both') {
    if (plan?.popular && isPopular(pick.event)) return via === 'taste' ? POPULAR : POPULAR_BOTH
    if (plan?.use_taste === false) return via === 'taste' ? COMING_UP : { label: VIA_LABELS.question, hint: VIA_HINTS.question }
  }
  return { label: VIA_LABELS[via], hint: VIA_HINTS[via] }
}

/** The More rows' titles for the answer's plan: the taste row is "More for you", or
 *  "More of your friends' plans" on a search of them, "More coming up" without the taste,
 *  or "More popular events" on a popularity search whose row starts with an event people
 *  are going to (the row is in that order). */
export function moreTitles(plan, taste = []) {
  let forYou = 'More for you'
  if (plan?.friends) forYou = "More of your friends' plans"
  else if (plan?.popular && isPopular(taste[0]?.event)) forYou = 'More popular events'
  else if (plan?.use_taste === false) forYou = 'More coming up'
  return { taste: forYou, question: 'More matching your question' }
}

/** The one-line why a card shows. A why code wrote from the student's taste (the More
 *  rows, and every pick of a no-model answer) is left out when they asked to leave their
 *  taste out: "You asked for arts & culture events" under "Coming up" answered a request
 *  they had just withdrawn. The model's own whys stay (the backend guards them). */
export function pickWhy(pick, plan, { codeWritten = false } = {}) {
  const why = pick?.why ?? ''
  if (codeWritten && pick?.via === 'taste' && plan?.use_taste === false) return ''
  return why
}

/** The categories a card's label names, its own first: when the answer searched by
 *  category and the card's own is not among those, the one it matched leads, "Academic ·
 *  Career", so the filter never looks ignored (review2 D9: under an "Academic" chip, AI
 *  talks labelled only "Career"). */
export function cardCategories(event, plan) {
  const own = event?.category ?? null
  const asked = plan?.categories ?? []
  if (!own) return []
  if (asked.length === 0 || asked.includes(own)) return [own]
  const matched = (event.categories ?? []).find((slug) => slug !== own && asked.includes(slug))
  return matched ? [matched, own] : [own]
}

export const NO_MODEL_BANNER = 'AI is offline — closest matches by keywords and your taste'
const NO_MODEL_EMPTY = 'Nothing matched your words. Try other words, or ask about a day or a topic.'
const NOTHING_FITS = "I couldn't find anything that fits. Try a broader question."
const OFF_TOPIC = "I can only help you find and choose events on Yardbird. Ask me what's happening on campus."
const ANSWERED = "Here's what I found."

/** What the assistant block says above its cards, for each status. The backend's own
 *  words when it wrote some (the composer's intro, its nothing-fits line, its canned
 *  decline); a code-written line when it did not (no_model answers ""). */
export function answerText(result) {
  const answer = (result?.answer ?? '').trim()
  switch (result?.status) {
    case 'no_model':
      return result.picks?.length || moreCount(result) ? '' : NO_MODEL_EMPTY
    case 'nothing_fits':
      return answer || NOTHING_FITS
    case 'off_topic':
      return answer || OFF_TOPIC
    default:
      return answer || (result?.picks?.length ? ANSWERED : NOTHING_FITS)
  }
}

// The loading skeleton's status line, staged so a slow answer reads as progress.
const LOADING_STEPS = [
  [0, 'Reading your question…'],
  [1200, 'Looking through upcoming events…'],
  [3500, 'Choosing the best fits…'],
  [9000, 'Still working on it…'],
]

/** The loading line `elapsed` ms after asking. */
export function loadingText(elapsed) {
  let text = LOADING_STEPS[0][1]
  for (const [after, words] of LOADING_STEPS) if (elapsed >= after) text = words
  return text
}

/** A failed /ask in words the user can act on, never the backend's own text. A request
 *  that never got an answer is the user's connection only when the browser says it is
 *  offline: a server error the browser hides behind CORS looks the same to fetch, and
 *  "check your connection" would send them hunting for a problem they do not have. */
export function chatErrorText(err) {
  if (err?.status === 429) return "You're asking quickly — try again in a minute."
  if (err?.status === 422) return "That question couldn't be read. Try rephrasing it."
  if (err?.status === undefined || err?.status === 0 || err instanceof TypeError) {
    const offline = typeof navigator !== 'undefined' && navigator.onLine === false
    return offline ? "You're offline. Check your connection, then try again." : "Couldn't reach Yardbird. Try again in a moment."
  }
  return 'Something went wrong answering that. Try again in a moment.'
}

// --- What a turn sends -----------------------------------------------------------------

const cut = (text, limit) => String(text ?? '').slice(0, limit)

/** The events an answer put in front of the user, in the order they read them: the
 *  picks, or with none (nothing fits) the closest ones from the More rows. What
 *  "the second one" in the next question points at. */
export function shownIds(result) {
  if (!result) return []
  if (result.picks?.length) return result.picks.slice(0, SHOWN_LIMIT).map((pick) => pick.event.id)
  const { question, taste } = moreSections(result)
  return [...question, ...taste].slice(0, SHOWN_LIMIT).map((pick) => pick.event.id)
}

/**
 * AskRequest.history for a question asked after `entries`: the last three exchanges,
 * oldest first, each answer with its text and the ids it showed. An answer replaced by
 * a chip edit right after it is left out (the edit is what the user now sees, and
 * "the first one" means its first card). Pending and failed answers say nothing.
 */
export function historyFor(entries) {
  const items = []
  for (const entry of entries ?? []) {
    if (entry.role === 'user') {
      const text = cut(entry.text, TURN_TEXT_LIMIT).trim()
      if (text) items.push({ role: 'user', text })
    } else if (entry.result) {
      const item = { role: 'assistant', text: cut(answerText(entry.result), TURN_TEXT_LIMIT), event_ids: shownIds(entry.result) }
      if (items.at(-1)?.role === 'assistant') items[items.length - 1] = item
      else items.push(item)
    }
  }
  return items.slice(-HISTORY_ITEMS)
}

/** The last answer's plan: the context a follow-up ("what about next week?") edits. */
export function lastPlan(entries) {
  for (let i = (entries?.length ?? 0) - 1; i >= 0; i -= 1) {
    if (entries[i].result?.plan) return entries[i].result.plan
  }
  return null
}

/** The AskRequest for a new question after `entries`. */
export function questionRequest(entries, question) {
  return { question: question.trim().slice(0, QUESTION_LIMIT), history: historyFor(entries), previous_plan: lastPlan(entries), replan: true }
}

/** The AskRequest after removing `chip` from an answer: the same question and turns, the
 *  plan without it, and replan: false so the server applies the plan as sent. */
export function chipRequest(entry, chip) {
  return { question: entry.question, history: entry.history ?? [], previous_plan: withoutChip(entry.result.plan, chip), replan: false }
}

// --- The plan as chips -------------------------------------------------------------------

const WHEN_LABELS = {
  today: 'Today',
  tomorrow: 'Tomorrow',
  this_weekend: 'This weekend',
  next_7_days: 'Next 7 days',
  next_week: 'Next week',
  this_month: 'This month',
}
const TIME_LABELS = { morning: 'Morning', afternoon: 'Afternoon', evening: 'Evening' }

/** '2026-12-03' -> 'Dec 3', read as that calendar day wherever the viewer is. */
function dayLabel(text) {
  const [year, month, day] = String(text).split('-').map(Number)
  if (!year || !month || !day) return String(text)
  return new Date(year, month - 1, day).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

/** The plan's dates as a chip: 'This weekend', 'Dec 3', 'Dec 3 – Dec 5'; '' for any date. */
export function whenLabel(plan) {
  if (!plan) return ''
  if (plan.when === 'specific_dates') {
    const from = plan.date_from ?? plan.date_to
    const to = plan.date_to ?? plan.date_from
    if (!from) return ''
    return from === to ? dayLabel(from) : `${dayLabel(from)} – ${dayLabel(to)}`
  }
  return WHEN_LABELS[plan.when] ?? ''
}

const and = (items) => (items.length <= 1 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`)

/** From this many subcategories (or tags) on, they show as one chip, "Lecture + 4 more":
 *  "any talks about AI?" plans five kinds of talk, and five chips of them (seven with the
 *  date and the category) buried the answer under its own filters. */
export const GROUP_FROM = Object.freeze({ subcategories: 2, tags: 3 })

/** The chips for one list-valued kind: one chip per value, or one chip for them all. */
function listChips(kind, prefix, slugs, label, relaxed) {
  if (slugs.length >= (GROUP_FROM[kind] ?? Infinity)) {
    const labels = slugs.map(label)
    return [{
      key: `${prefix}:*`, kind, value: null, values: [...slugs], label: `${labels[0]} + ${labels.length - 1} more`,
      full: and(labels), relaxed,
    }]
  }
  return slugs.map((slug) => ({ key: `${prefix}:${slug}`, kind, value: slug, label: label(slug), relaxed }))
}

/**
 * The filters an answer applied (AskResult.plan), as chips: the dates, the time of day,
 * the categories, subcategories, tags and schools it narrowed to, whose plans it read
 * (friends going, or one chip per friend named), "Popular", and "Your plans". Each
 * { key, kind, value, label, relaxed }; `relaxed` when the search had to drop it to find
 * enough (plan.relaxed), which the chip shows struck through. Several subcategories (or
 * many tags) are one chip with `values` (every slug) and `full` (every name), and
 * removing it drops them all. Only a search has filters: an answer about shown events, a
 * greeting or a decline has none.
 */
export function planChips(plan) {
  if (!plan || (plan.intent && plan.intent !== 'find_events')) return []
  const relaxed = new Set(plan.relaxed ?? [])
  const chips = []
  const when = whenLabel(plan)
  if (when) chips.push({ key: 'when', kind: 'when', value: plan.when, label: when, relaxed: relaxed.has('window') })
  if (plan.time_of_day && plan.time_of_day !== 'any') {
    chips.push({ key: 'time', kind: 'time_of_day', value: plan.time_of_day, label: TIME_LABELS[plan.time_of_day] ?? plan.time_of_day, relaxed: relaxed.has('time_of_day') })
  }
  for (const slug of plan.categories ?? []) chips.push({ key: `c:${slug}`, kind: 'categories', value: slug, label: categoryLabel(slug), relaxed: false })
  chips.push(...listChips('subcategories', 's', plan.subcategories ?? [], tagLabel, relaxed.has('subcategories')))
  chips.push(...listChips('tags', 't', plan.tags ?? [], tagLabel, relaxed.has('tags')))
  for (const id of plan.sources ?? []) chips.push({ key: `src:${id}`, kind: 'sources', value: id, label: sourceLabel(id), relaxed: false })
  // Friends' plans: one chip per friend named (usernames, written with their @ as the app
  // writes them everywhere), else one for all friends. Never relaxed.
  const names = plan.friends ? (plan.friend_names ?? []) : []
  for (const name of names) chips.push({ key: `f:${name}`, kind: 'friend_names', value: name, label: `@${name}'s plans`, relaxed: false })
  if (plan.friends && names.length === 0) chips.push({ key: 'friends', kind: 'friends', value: true, label: 'Friends going', relaxed: false })
  if (plan.popular) chips.push({ key: 'popular', kind: 'popular', value: true, label: 'Popular', relaxed: false })
  if (plan.only_saved) chips.push({ key: 'saved', kind: 'only_saved', value: true, label: 'Your plans', relaxed: false })
  return chips
}

// What the server sets on a plan it returns; never sent back as part of an edit.
const SERVER_SET = ['start_after', 'start_before', 'relaxed']

/** `plan` without `chip`: dates back to any date, the time of day to any time, the slug
 *  (or a grouped chip's every slug) out of its list, "Your plans", "Friends going" (and
 *  any names with it) and "Popular" off. Taking out the last friend's name leaves all
 *  friends' plans, a step wider, as a subcategory widens to its category. The server-set
 *  fields are dropped. */
export function withoutChip(plan, chip) {
  const next = { ...plan }
  for (const key of SERVER_SET) delete next[key]
  if (chip.kind === 'when') Object.assign(next, { when: 'any', date_from: null, date_to: null })
  else if (chip.kind === 'time_of_day') next.time_of_day = 'any'
  else if (chip.kind === 'only_saved') next.only_saved = false
  else if (chip.kind === 'friends') Object.assign(next, { friends: false, friend_names: [] })
  else if (chip.kind === 'popular') next.popular = false
  else if (chip.values) next[chip.kind] = (plan[chip.kind] ?? []).filter((value) => !chip.values.includes(value))
  else next[chip.kind] = (plan[chip.kind] ?? []).filter((value) => value !== chip.value)
  return next
}

/** The heading over an answer made by removing `chip`: Without “This weekend”. */
export function withoutHeading(chip) {
  return `Without “${chip.label}”`
}

/**
 * The line under the chips of a search that had to drop constraints: the backend's own
 * (AskResult.note), written in code from what fit before each step and only for the steps
 * the picks show: "Only 2 in the evening, so I also looked at other times of day." null
 * when it sent none, which includes an answer from before the field existed: the struck
 * chips still say what was dropped. (Chat used to write this line itself from
 * plan.relaxed, "Nothing in the evening, so I widened to any time", above two evening
 * screenings: it knew neither the count nor which steps the picks broke, review2 D2.)
 */
export function answerNote(result) {
  const note = typeof result?.note === 'string' ? result.note.trim() : ''
  return note || null
}

// --- Picks and the More rows ---------------------------------------------------------------

/** How many of a More row's cards show before "Show all": two lines of two. Ten more
 *  (one channel's whole list) under every answer made each answer two screens long and
 *  pushed the next question out of sight. */
export const MORE_PREVIEW = 4

/** How picks are laid out by count: one is a hero card, two or three a row, four to six
 *  a two-column grid (a carousel on phones). */
export function pickLayout(count) {
  if (!count) return 'none'
  if (count === 1) return 'hero'
  if (count <= 3) return 'row'
  return 'grid'
}

/** An answer's layout from its picks: an answer only about events the answer before
 *  showed ("is it free?") lists them as compact rows, since their full cards are just
 *  above; else by count (pickLayout). */
export function answerLayout(picks) {
  const list = picks ?? []
  if (list.length > 0 && list.every((pick) => pick?.via === 'shown')) return 'compact'
  return pickLayout(list.length)
}

/**
 * The two More rows (AskResult.more): each channel's candidates the composer did not
 * pick, each event shown once on the whole answer. The backend already lists an event
 * both channels found under the question only; this also drops anything the picks or
 * the question row show.
 */
export function moreSections(result) {
  const seen = new Set((result?.picks ?? []).map((pick) => pick.event.id))
  const take = (list) =>
    (list ?? []).filter((pick) => {
      if (!pick?.event || seen.has(pick.event.id)) return false
      seen.add(pick.event.id)
      return true
    })
  const question = take(result?.more?.question)
  const taste = take(result?.more?.taste)
  return { taste, question }
}

function moreCount(result) {
  const { taste, question } = moreSections(result)
  return taste.length + question.length
}

/** Every event an entry shows (picks, then both More rows), once each. */
export function entryEvents(entry) {
  if (!entry?.result) return []
  const { taste, question } = moreSections(entry.result)
  return [...(entry.result.picks ?? []), ...question, ...taste].map((pick) => pick.event)
}

/** Every event in the conversation, once each: what ?event= is looked up in. */
export function conversationEvents(entries) {
  const byId = new Map()
  for (const entry of entries ?? []) for (const event of entryEvents(entry)) if (!byId.has(event.id)) byId.set(event.id, event)
  return [...byId.values()]
}

// --- Decisions made anywhere (eventBus.js) ----------------------------------------------

function applyToPicks(picks, change) {
  if (!Array.isArray(picks)) return picks
  let changed = false
  const next = picks.map((pick) => {
    if (pick?.event?.id !== change.id) return pick
    const event = mergeEventChange(pick.event, change)
    if (event === pick.event) return pick
    changed = true
    return { ...pick, event }
  })
  return changed ? next : picks
}

/** `entries` with a published decision applied to every card that shows the event; the
 *  same array when no card does. A removal ({id, removed}) leaves the cards: an answer
 *  is a record of what was said, and the card shows its state. */
export function applyToEntries(entries, change) {
  if (!Array.isArray(entries) || !change || change.id == null || change.removed) return entries
  let changed = false
  const next = entries.map((entry) => {
    const result = entry.result
    if (!result) return entry
    const picks = applyToPicks(result.picks, change)
    const taste = applyToPicks(result.more?.taste, change)
    const question = applyToPicks(result.more?.question, change)
    if (picks === result.picks && taste === result.more?.taste && question === result.more?.question) return entry
    changed = true
    return {
      ...entry,
      result: { ...result, picks, events: (picks ?? []).map((pick) => pick.event), more: { ...result.more, taste, question } },
    }
  })
  return changed ? next : entries
}

// --- The conversation in sessionStorage ------------------------------------------------------

let counter = 0
/** An id for a new entry, unique in this tab. */
export function entryId() {
  counter += 1
  return `${Date.now().toString(36)}-${counter}`
}

/** Where one account's conversation is kept. Per account, so a second account signing in
 *  on the same tab starts with an empty chat. */
export function storageKey(user) {
  return `yardbird.chat.${String(user ?? '').toLowerCase()}`
}

/** The saved conversation, or []. A pending answer from before a reload never arrives,
 *  so it comes back as a failure the user can retry. */
export function loadConversation(user) {
  if (!user) return []
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey(user)) ?? '[]')
    if (!Array.isArray(saved)) return []
    return saved
      .filter((entry) => entry && (entry.role === 'user' || entry.role === 'assistant') && entry.id)
      .map((entry) =>
        entry.pending
          ? { ...entry, pending: false, error: 'The answer was interrupted. Try again.', request: entry.request ?? null }
          : entry,
      )
  } catch {
    return []
  }
}

/** Save the conversation (the latest entries only). Storage that is full, off or
 *  missing loses the copy, never the chat on screen. */
export function saveConversation(user, entries) {
  if (!user) return
  try {
    const key = storageKey(user)
    if (!entries?.length) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key, JSON.stringify(entries.slice(-STORED_ENTRIES)))
  } catch {
    // Full or blocked: the chat goes on; only a reload would lose it.
  }
}
