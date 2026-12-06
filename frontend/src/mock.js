// MOCK backend. Used only when VITE_USE_MOCK=true (see api.js); never in a real build.
//
// A local stand-in for every backend endpoint the frontend calls, with the same names
// and arguments as api.js, so the whole app runs with no backend at all. It doubles as
// a reference for the backend: each function does what contracts/openapi.yaml and
// frontend/BACKEND_NEEDS.md ask of the route named above it, errors included, and
// src/mock.test.js checks it.
//
// Data. Events come from contracts/fixtures/events.json, dressed to look like the real
// thing: their placeholder sources become the real targets they resemble
// (SOURCE_ALIASES), their taxonomy tags are derived the way the backend's rules and
// classifier would (taxonomyTags), their example.edu images (which never load) are
// dropped so cards draw their own art, and, outside tests, their dates move forward by
// whole weeks so every one is upcoming. Accounts, plans, friends, profiles, daily picks
// and everything an admin changes are kept in this browser's localStorage, so they
// survive a reload the way real data would. Clearing the site's data starts over.
//
// Demo people (outside tests): two accounts, maya and theo, are created on first load.
// Every account is friends with maya, who is going to two of the first upcoming events
// (her Maybe stays private), and finds a friend request from theo waiting, so Social,
// friends' plans, the friends reason and the request badge have something to show.
//
// Ranking. getFeed is a small Pecking Order ("the ranking" below): tastes from the
// user's decisions (Going +2, Maybe +1, heart +1, Not for me -2) and stated picks (+1,
// less_ picks -1), shrunk toward the crowd's (everyone else's decisions); each card's
// score a sum of named terms (its tags' tastes, the clock, friends going), with `match`
// tiers, `reasons` and `personalized` exactly as the contract defines them.
//
// The assistant. ask() and the daily picks follow the backend's pipeline (plan, gather
// two channels, compose, guard) with a keyword planner and a deterministic composer in
// place of the model; the composer's words start "Mock answer:". VITE_MOCK_MODEL=off,
// or localStorage 'yardbird.mockModel' = 'off' in a running demo, stands for
// llm-service with no model: ask answers status 'no_model' and the picks fall back to
// the top of the feed.
//
// The recap (getRecap): the mock has no past, so a recap tells a sample history, the
// fixture events moved into the month asked for, with every number worked out from them
// the way backend/app/recap.py does.
//
// Admin: an account whose email starts with "admin" (say admin@college.edu) has the
// admin role. That stands in for the real backend's ADMIN_EMAILS. Roles an admin
// changes on /manage/users stick. Overrides, hidden and duplicate marks, and events
// added by hand change what users see, as on the backend.
//
// Deliberate differences from the real backend:
// - Passwords sit in plain text in localStorage. Use made-up accounts only.
// - The user is identified by the email saved next to the token, not by the token itself.
// - The classifier is a handful of rules, retrieval is a word match, and the ranking
//   learns from explicit decisions and stated picks only: implicit signals are kept
//   (postSignals) but not learned from. It has no neighbours term and no variety pass
//   (pecking.vary), and a user with no history gets the crowd and the clock's order
//   rather than pecking.spread's mix of categories. A pick is one outcome of +1 (a
//   less_ pick -1) among the user's own, not pecking.stated's fixed place on the centred
//   scale. The backend's rules for tags on most events (ranking.common_tags, from 50
//   events) and for called-off listings (ranking.called_off) have nothing to act on in
//   the fixtures and are left out.

import { ApiError } from './errors.js'
import { getEmail, getToken } from './auth.js'
import fixtures from '../../contracts/fixtures/events.json'
import targets from '../../contracts/fixtures/targets.json'
import taxonomy from '../../contracts/taxonomy.json'
import profileSchema from '../../contracts/profile.schema.json'

const TESTING = import.meta.env.MODE === 'test'
// Outside tests the fixtures are dressed as a live campus: dates moved forward, demo
// people. The tests that check the dressing turn it on with VITE_MOCK_DEMO=true.
const DEMO = !TESTING || import.meta.env.VITE_MOCK_DEMO === 'true'
const DELAY_MS = TESTING ? 0 : 300 // visible loading states; instant tests
const STORAGE_KEY = 'yardbird.mock'
const MODEL_KEY = 'yardbird.mockModel'
// event.schema.json's category hint: what ManualEvent and EventOverrides accept.
const HINT_CATEGORIES = ['career', 'social', 'academic', 'other']
// The fields an admin may override (db.OVERRIDABLE_FIELDS), and exactly the fields of a ManualEvent.
const EDITABLE = [
  'title', 'description', 'category', 'start_time', 'end_time',
  'location_name', 'location_address', 'location_lat', 'location_lng',
  'image_url', 'rsvp_url', 'source_url',
]
const MANUAL_ID_BASE = 1000 // ids of events added by hand start here, clear of the fixtures
const MANUAL_SOURCE = 'manual'
const HOUR_MS = 60 * 60 * 1000
const DAY_MS = 24 * HOUR_MS
const WEEK_MS = 7 * DAY_MS

const sleep = () => new Promise((resolve) => setTimeout(resolve, DELAY_MS))

/** False while the mock stands for llm-service with no model behind it. Read on every
 *  call, so a running demo (or a test) can flip it. */
function modelAvailable() {
  if (import.meta.env.VITE_MOCK_MODEL === 'off') return false
  try {
    return localStorage.getItem(MODEL_KEY) !== 'off'
  } catch {
    return true
  }
}

// -- time in America/New_York ---------------------------------------------------
//
// The backend judges days, evenings and weekends on the venue's clock (tagging.LOCAL_TZ,
// the daily picks' day), whatever the viewer's zone, and so does the mock.

const NY = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', hourCycle: 'h23', weekday: 'short',
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
})
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const WEEKDAY_NAMES = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
  'October', 'November', 'December']
const EVENING_HOUR = 17 // tagging.EVENING_HOUR
const pad = (n) => String(n).padStart(2, '0')

/** The New York wall clock at an instant: {year, month (1-12), day, hour, minute, second, weekday (0 is Sunday)}. */
function nyClock(ms) {
  const p = Object.fromEntries(NY.formatToParts(ms).map((part) => [part.type, part.value]))
  return {
    year: Number(p.year), month: Number(p.month), day: Number(p.day), hour: Number(p.hour) % 24,
    minute: Number(p.minute), second: Number(p.second), weekday: WEEKDAYS.indexOf(p.weekday),
  }
}

/** New York's offset from UTC at an instant, in ms: -4 h in summer, -5 h in winter. */
function nyOffset(ms) {
  const c = nyClock(ms)
  return Date.UTC(c.year, c.month - 1, c.day, c.hour, c.minute, c.second) - Math.floor(ms / 1000) * 1000
}

/** The instant a New York wall-clock time names. Fields may overflow (day 32 is the 1st
 *  of the next month), as in Date.UTC. */
function nyInstant(year, month, day, hour = 0, minute = 0, second = 0) {
  const wall = Date.UTC(year, month - 1, day, hour, minute, second)
  return wall - nyOffset(wall - nyOffset(wall))
}

/** An instant as ISO 8601 on New York's clock, with its offset: "2026-11-21T14:00:00-05:00". */
function nyIso(ms) {
  const c = nyClock(ms)
  const offset = nyOffset(ms) / 60000
  const abs = Math.abs(offset)
  return `${c.year}-${pad(c.month)}-${pad(c.day)}T${pad(c.hour)}:${pad(c.minute)}:${pad(c.second)}`
    + `${offset < 0 ? '-' : '+'}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`
}

/** "YYYY-MM-DD": the New York day an instant falls on. */
function nyDay(ms) {
  const c = nyClock(ms)
  return `${c.year}-${pad(c.month)}-${pad(c.day)}`
}

/** New York midnight starting the day `days` after the one holding `ms`. */
function nyMidnight(ms, days = 0) {
  const c = nyClock(ms)
  return nyInstant(c.year, c.month, c.day + days)
}

/** "YYYY-MM-DD" -> its New York midnight; null for anything that is not a real date. */
function dayStart(text) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(typeof text === 'string' ? text : '')
  if (!m) return null
  const ms = nyInstant(Number(m[1]), Number(m[2]), Number(m[3]))
  return nyDay(ms) === text ? ms : null // 2026-02-30 is not a day
}

/** "Saturday, November 21 at 2:00 PM": a time in words, on New York's clock. */
function whenInWords(ms) {
  const c = nyClock(ms)
  const hour = c.hour % 12 || 12
  return `${WEEKDAY_NAMES[c.weekday]}, ${MONTH_NAMES[c.month - 1]} ${c.day} at ${hour}:${pad(c.minute)} ${c.hour < 12 ? 'AM' : 'PM'}`
}

/** "today", "tomorrow", "on Saturday", "on Dec 3": when an event is, from `now`. */
function dayInWords(ms, now) {
  const days = Math.round((nyMidnight(ms) - nyMidnight(now)) / DAY_MS)
  if (days <= 0) return 'today'
  if (days === 1) return 'tomorrow'
  const c = nyClock(ms)
  return days < 7 ? `on ${WEEKDAY_NAMES[c.weekday]}` : `on ${MONTH_NAMES[c.month - 1].slice(0, 3)} ${c.day}`
}

// -- the vocabulary: contracts/taxonomy.json and the targets' labels ------------

/** slug -> {kind: 'category' | 'subcategory' | 'tag', label, parent?, group?}. `tag` is a general tag. */
const VOCAB = new Map()
for (const category of taxonomy.categories) {
  VOCAB.set(category.slug, { kind: 'category', label: category.label })
  for (const sub of category.subcategories) {
    VOCAB.set(sub.slug, { kind: 'subcategory', label: sub.label, parent: category.slug })
  }
}
for (const tag of taxonomy.general) VOCAB.set(tag.slug, { kind: 'tag', label: tag.label, group: tag.group })
const TIMING_TAGS = new Set(taxonomy.general.filter((t) => t.group === 'timing').map((t) => t.slug))
// Who the user is, for the written profile's "Who:" line (persona.WHO_WORDS: the quiz's
// "I'm a…" choices, each as one person: "Who: a grad student"). The other audience tags
// describe events, so they go under "Prefers:" in the reasons' words, or in words of
// their own where those read badly as a preference (persona.PREFERS_WORDS).
const WHO_WORDS = new Map([
  ['undergrads', 'an undergrad'], ['grad-students', 'a grad student'], ['faculty-staff', 'faculty or staff'], ['alumni', 'an alum'],
])
const WHO_TAGS = new Set(WHO_WORDS.keys())
const PREFERS_WORDS = new Map([['families-kids', 'family-friendly events']])
const SOURCE_IDS = new Set(targets.map((t) => t.source_id))
const SOURCE_LABELS = new Map(targets.map((t) => [t.source_id, t.label ?? t.source_id]))
const SOURCE_PREFIX = 'source:'
// Calendars that list other people's events (db.AGGREGATOR_SOURCES): the Gazette lists
// every school's. Never a taste (ranking.in_vocabulary): no source:<id> in a bag, and a
// profile pick of one is ignored.
const AGGREGATOR_SOURCES = new Set(['harvard_gazette'])
const inVocabulary = (tag) => !(tag.startsWith(SOURCE_PREFIX) && AGGREGATOR_SOURCES.has(tag.slice(SOURCE_PREFIX.length)))

/** The name users see for a source (ranking.source_label): its target's label. */
function sourceLabel(id) {
  if (id === MANUAL_SOURCE) return 'Yardbird'
  return SOURCE_LABELS.get(id) ?? id.split('_').map((w) => (w ? w[0].toUpperCase() + w.slice(1) : w)).join(' ')
}

/** A bag slug in words: "Harvard SEAS", "Arts & Culture", "machine learning". */
function labelOf(tag) {
  if (tag.startsWith(SOURCE_PREFIX)) return sourceLabel(tag.slice(SOURCE_PREFIX.length))
  return VOCAB.get(tag)?.label ?? tag.replace(/-/g, ' ')
}

/** What kind of slug a bag tag is (TasteTerm.kind). */
function kindOf(tag) {
  if (tag.startsWith(SOURCE_PREFIX)) return 'source'
  return VOCAB.get(tag)?.kind ?? 'keyword'
}

// Words a label keeps capitalized inside a sentence (ranking.PROPER_WORDS).
const PROPER_WORDS = new Set(['Harvard', 'MIT', 'Boston', 'Cambridge'])

/** A label inside a sentence: "Arts & Culture" -> "arts & culture"; acronyms and names kept. */
const lowerFirst = (label) =>
  label
    .split(' ')
    .map((w) => ((w.length > 1 && w === w.toUpperCase() && /[A-Z]/.test(w)) || PROPER_WORDS.has(w) ? w : w.toLowerCase()))
    .join(' ')

// The general tags whose label does not read as "<label> events" inside a sentence
// (ranking.TAG_PHRASES). "virtual" is the taxonomy's; the app says Online everywhere.
const TAG_PHRASES = {
  'in-person': 'in-person events',
  virtual: 'online events',
  'all-day': 'all-day events',
  'multi-day': 'multi-day events',
  'registration-required': 'events that need registration',
  'walk-in': 'walk-in events',
  'harvard-id-required': 'events that need a Harvard ID',
  'open-to-public': 'events open to the public',
  'food-provided': 'events with food',
  undergrads: 'events for undergrads',
  'grad-students': 'events for grad students',
  'faculty-staff': 'events for faculty and staff',
  alumni: 'events for alumni',
  'families-kids': 'events for families and kids',
}

/** A tag as a thing one likes: "Harvard SEAS events", "evening events", "events with
 *  food", "events about machine learning" (ranking.attribute_words). */
function attribute(tag) {
  if (Object.hasOwn(TAG_PHRASES, tag)) return TAG_PHRASES[tag]
  const kind = kindOf(tag)
  if (kind === 'source') return `${labelOf(tag)} events`
  if (kind === 'keyword') return `events about ${labelOf(tag)}` // a keyword keeps its own case (ranking.keyword_case)
  return `${lowerFirst(labelOf(tag))} events`
}

// -- the fixture events, dressed as a live campus --------------------------------

// The fixtures' placeholder sources as the real targets their events resemble, so source
// labels, source picks and the Organizer filter work as they do on real data.
const SOURCE_ALIASES = { career_center: 'harvard_ocs', cs_department: 'harvard_seas', student_union: 'harvard_gazette' }
// The fixtures' images live on example.edu, which never resolves: a broken image and a
// console error per card. Without one a card draws its own art, as for a real event
// that has no image.
const UNREACHABLE_IMAGE = /^https?:\/\/([^/]+\.)?example\.edu\//i

/** An ISO time moved `weeks` weeks later on New York's wall clock, so 2 PM stays 2 PM
 *  across a daylight-saving change. */
function shiftIso(iso, weeks) {
  if (!iso || !weeks) return iso ?? null
  const c = nyClock(Date.parse(iso))
  return nyIso(nyInstant(c.year, c.month, c.day + 7 * weeks, c.hour, c.minute, c.second))
}

/** The fewest whole weeks that make every fixture upcoming now (0 when they already are).
 *  Whole weeks keep each event on its weekday: Thursday's trivia stays on a Thursday. */
function weeksUntilUpcoming(events) {
  const now = Date.now()
  const ends = events.map((e) => e.end_time ?? e.start_time)
  const earliest = Math.min(...ends.map((iso) => Date.parse(iso)))
  for (let weeks = Math.max(0, Math.floor((now - earliest) / WEEK_MS)); weeks < 2000; weeks += 1) {
    if (ends.every((iso) => Date.parse(shiftIso(iso, weeks)) >= now)) return weeks
  }
  return 0
}

const SHIFT_WEEKS = DEMO ? weeksUntilUpcoming(fixtures) : 0

/**
 * Fixture event (contracts/event.schema.json) -> the flat row the backend's events
 * table holds. Ids are 1-based positions, like the backend's SERIAL column after a
 * fresh ingest.
 */
function toRow(event, index) {
  return {
    id: index + 1,
    source_id: SOURCE_ALIASES[event.source_id] ?? event.source_id,
    external_id: event.external_id,
    source_url: event.source_url,
    title: event.title,
    description: event.description ?? null,
    category: event.category ?? null,
    start_time: shiftIso(event.start_time, SHIFT_WEEKS),
    end_time: shiftIso(event.end_time ?? null, SHIFT_WEEKS),
    location_name: event.location?.name ?? null,
    location_address: event.location?.address ?? null,
    location_lat: event.location?.lat ?? null,
    location_lng: event.location?.lng ?? null,
    image_url: event.image_url && !UNREACHABLE_IMAGE.test(event.image_url) ? event.image_url : null,
    rsvp_url: event.rsvp_url ?? null,
    tags: event.tags ?? [],
    extracted_at: event.extracted_at,
    confidence: event.confidence ?? null,
  }
}

const fixtureRows = fixtures.map(toRow)
const byStartTime = (a, b) => Date.parse(a.start_time) - Date.parse(b.start_time) || a.id - b.id

// -- taxonomy tags: what the backend's rules and classifier would say ------------

// app/tagging.py's maps, the entries the fixtures and common listings use: the
// extractor's flags to general tags, and the source labels that settle a subcategory.
const HINT_GENERAL = {
  free: 'free', ticketed: 'ticketed', 'registration-required': 'registration-required', 'walk-in': 'walk-in',
  'harvard-id-required': 'harvard-id-required', 'in-person': 'in-person', virtual: 'virtual', hybrid: 'hybrid',
  'all-day': 'all-day', online: 'virtual', 'in-person-only': 'in-person', 'sold-out': 'ticketed',
}
const HINT_SUBCATEGORY = {
  'career-fair': 'career-fair', 'job-fair': 'career-fair', 'info-session': 'info-session', networking: 'networking',
  'mock-interview': 'interview-prep', 'case-interview': 'interview-prep', resume: 'career-skills',
  startups: 'entrepreneurship', startup: 'entrepreneurship', 'grad-school': 'grad-school',
  fellowship: 'fellowships-funding', lecture: 'lecture', seminar: 'seminar-colloquium',
  colloquium: 'seminar-colloquium', conference: 'conference-symposium', panel: 'panel-discussion',
  workshop: 'workshop-training', 'reading-group': 'reading-group', 'thesis-defense': 'thesis-defense',
  'book-talk': 'book-talk', 'office-hours': 'office-hours', party: 'party-mixer', mixer: 'party-mixer',
  reception: 'party-mixer', trivia: 'games-trivia', games: 'games-trivia', festival: 'festival-celebration',
  exhibition: 'exhibition', film: 'film-screening', screening: 'film-screening', music: 'music-concert',
  concert: 'music-concert', performance: 'theater-dance', theater: 'theater-dance', dance: 'theater-dance',
  comedy: 'comedy-open-mic', 'open-mic': 'comedy-open-mic', poetry: 'literary-reading', reading: 'literary-reading',
  tour: 'tour', yoga: 'fitness-class', fitness: 'fitness-class', sports: 'sports-game', intramural: 'sports-game',
  outdoors: 'outdoor-recreation', hiking: 'outdoor-recreation', 'mental-health': 'mental-health',
  wellness: 'mental-health', volunteering: 'volunteering-service', volunteer: 'volunteering-service',
  service: 'volunteering-service', activism: 'activism-advocacy', politics: 'politics-policy',
  policy: 'politics-policy', 'town-hall': 'governance-town-hall', 'student-government': 'governance-town-hall',
  religion: 'religious-spiritual', 'diversity-inclusion': 'diversity-inclusion',
  'open-house': 'orientation-open-house', orientation: 'orientation-open-house',
}
// What the classifier adds in real mode: hints it reads more freely than the rules, and
// the general tags its taxonomy descriptions let it read off the page ("Food or
// refreshments are served, as stated on the page").
const CLASSIFIER_SUBCATEGORY = {
  interviews: 'interview-prep', industry: 'industry-talk', food: 'food-drink', coffee: 'food-drink',
  culture: 'cultural-affinity',
}
const CLASSIFIER_GENERAL = { 'drop-in': 'walk-in', 'grad-students': 'grad-students', seniors: 'undergrads' }
const PAGE_RULES = [
  ['free', /\bfree (for|to attend|admission)\b|\bno (cost|charge)\b/i],
  ['ticketed', /\btickets?\b[^.]*\$\d/i],
  ['walk-in', /\bno appointment\b|\bdrop (by|in)\b|\bwalk up\b|first come, first served/i],
  ['harvard-id-required', /\b(bring your id|student id|harvard id)\b/i],
  ['food-provided', /\b(lunch|dinner|breakfast) provided\b|\bpizza\b|\brefreshments\b|\bsnacks\b|\bpopcorn\b|\bfood trucks\b|\bpastries\b|\bdishes from\b/i],
  ['undergrads', /\bundergrad/i],
  ['grad-students', /\bgraduate students\b/i],
  ['families-kids', /\bfamilies\b|\bfor kids\b|\bchildren\b/i],
]

/** tagging.timing_tags on New York's clock: all-day, or morning / afternoon / evening by
 *  the start hour; weekend; multi-day for more than 24 hours. */
function timingTags(startIso, endIso, allDay) {
  const start = Date.parse(startIso)
  if (Number.isNaN(start)) return []
  const clock = nyClock(start)
  const tags = []
  if (allDay) tags.push('all-day')
  else tags.push(clock.hour < 12 ? 'morning' : clock.hour < EVENING_HOUR ? 'afternoon' : 'evening')
  if (clock.weekday === 0 || clock.weekday === 6) tags.push('weekend')
  if (endIso && Date.parse(endIso) - start > DAY_MS) tags.push('multi-day')
  return tags
}

/**
 * An event's taxonomy tags, as EventCard carries them (main.tag_fields): the rules of
 * tagging.rule_tags (the category hint, then the parents of mapped subcategories, at
 * most two; subcategories under those, at most three; general tags from the flags and
 * the clock) plus the classifier's usual additions. The extractor tags nothing maps
 * stand for the classifier's keywords.
 */
function taxonomyTags(e) {
  const hints = (e.tags ?? []).map((h) => String(h).trim().toLowerCase()).filter(Boolean)
  const add = (list, slug) => {
    if (slug && VOCAB.has(slug) && !list.includes(slug)) list.push(slug)
  }
  // Own keys only: a source label like "constructor" must not find Object.prototype's.
  const lookup = (map, key) => (Object.hasOwn(map, key) ? map[key] : undefined)
  const general = []
  for (const hint of hints) add(general, lookup(HINT_GENERAL, hint) ?? lookup(CLASSIFIER_GENERAL, hint))
  for (const [slug, words] of PAGE_RULES) if (words.test(e.description ?? '')) add(general, slug)
  if (e.rsvp_url || general.includes('ticketed')) add(general, 'registration-required')
  if (/\b(online|zoom|virtual)\b/i.test(e.location_name ?? '')) add(general, 'virtual')
  else if (!general.includes('virtual') && (e.location_name || e.location_lat != null)) add(general, 'in-person')
  for (const tag of timingTags(e.start_time, e.end_time, general.includes('all-day'))) add(general, tag)

  const found = []
  for (const hint of hints) add(found, lookup(HINT_SUBCATEGORY, hint) ?? lookup(CLASSIFIER_SUBCATEGORY, hint))
  const parent = (sub) => VOCAB.get(sub).parent
  const hint = e.category && e.category !== 'other' && VOCAB.get(e.category)?.kind === 'category' ? e.category : null
  let categories = hint ? [hint] : []
  for (const sub of found) if (!categories.includes(parent(sub))) categories.push(parent(sub))
  // The classifier files a film screening under Arts & Culture whatever the listing
  // filed it under: when no subcategory sits under the hint, the first one's parent leads.
  if (hint && found.length > 0 && !found.some((sub) => parent(sub) === hint)) {
    const lead = parent(found[0])
    categories = [lead, ...categories.filter((c) => c !== lead)]
  }
  if (categories.length === 0) categories = ['other']
  categories = categories.slice(0, 2)
  const subcategories = found.filter((sub) => categories.includes(parent(sub))).slice(0, 3)
  const consumed = (h) => [HINT_GENERAL, CLASSIFIER_GENERAL, HINT_SUBCATEGORY, CLASSIFIER_SUBCATEGORY]
    .some((map) => lookup(map, h) !== undefined) || VOCAB.has(h)
  const keywords = [...new Set(hints.filter((h) => !consumed(h)))].sort()
  return { categories, subcategories, general_tags: general, keywords }
}

// -- storage ---------------------------------------------------------------------

// What the real backend keeps in Postgres, kept here in localStorage instead:
//   users: { email: password }                         the users table; ids are insertion order
//   lists: { email: { rsvps: { eventId: 'going' | 'interested' },   the rsvps table
//                     hidden: [eventId],                 latest interaction is a dislike
//                     liked: { eventId: true },          latest interaction is a like
//                     at: { eventId: iso } } }           when the pair's decision last changed
//   usernames: { email: username }                      users.username, set at registration
//   friendships: { 'a@x b@y': { status, requested_by } }  one entry per pair, emails sorted
//   roles: { email: 'user' | 'admin' }                 only the accounts whose role an admin changed
//   profiles: { email: profile }                        users.profile (contracts/profile.schema.json)
//   onboarded: { email: iso }                           users.onboarded_at: set by the first PUT /me/profile
//   picks: { email: { 'YYYY-MM-DD': { mode, picks: [{event_id, why, via}], generated_at,
//                                     seen_at, refreshes } } }   scout_picks: the daily picks
//   demo: { email: true }                               accounts that have met the demo people
//   signals: [...]                                      POST /signals, newest last, capped
//   admin: { overrides: { eventId: {...} },            events.admin_overrides
//            hidden: [eventId],                        events.hidden
//            duplicates: { eventId: otherId },         events.duplicate_of
//            updated: { eventId: iso },                events.admin_updated_at
//            manual: [row] }                           the rows with source_id "manual"

// The five free-text fields profile schema v1 had. Migration 0021 strips them from
// stored profiles and PUT drops them for one release; the mock does both.
const LEGACY_PROFILE_KEYS = ['about', 'interests', 'looking_for', 'avoid', 'availability']

// Two people every account meets in a demo: maya, a friend going to two of the first
// upcoming events (her Maybe on a third stays private), and theo, whose friend request
// waits. Fixture ids: 9 Fall Fest, 10 the trivia night, 16 the documentary night, 1
// the career fair, 22 the ML infrastructure talk. Their decisions are also the crowd.
const DEMO_PEOPLE = [
  {
    email: 'maya@yardbird.demo', username: 'maya', friendship: 'accepted',
    rsvps: { 9: 'going', 10: 'going', 16: 'interested' }, liked: {},
  },
  { email: 'theo@yardbird.demo', username: 'theo', friendship: 'pending', rsvps: { 1: 'going' }, liked: { 22: true } },
]

function seedDemoPeople(data) {
  for (const person of DEMO_PEOPLE) {
    if (Object.hasOwn(data.users, person.email) || Object.values(data.usernames).includes(person.username)) continue
    data.users[person.email] = '' // nobody signs in as them: every real password has at least 8 characters
    data.usernames[person.email] = person.username
    data.onboarded[person.email] = new Date().toISOString()
    data.lists[person.email] = { rsvps: { ...person.rsvps }, hidden: [], liked: { ...person.liked }, at: {} }
  }
}

function load() {
  let saved = null
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY))
  } catch {
    // Storage blocked or unreadable: start empty.
  }
  const data = saved?.users && saved?.lists ? saved : { users: {}, lists: {} }
  // Blobs saved by earlier versions of the mock lack some of these.
  data.usernames ??= {}
  data.friendships ??= {}
  data.roles ??= {}
  data.profiles ??= {}
  data.onboarded ??= {}
  data.signals ??= [] // implicit signals (POST /signals), newest last, capped
  data.picks ??= {}
  data.notify ??= {} // per email: the daily email, and the mock's pretend WhatsApp link
  data.demo ??= {}
  data.admin ??= {}
  for (const [key, empty] of Object.entries({ overrides: {}, hidden: [], duplicates: {}, updated: {}, manual: [] })) {
    data.admin[key] ??= empty
  }
  for (const list of Object.values(data.lists)) {
    // Lists saved before the heart (Interested) existed lack `liked`; for a while it was an array.
    if (Array.isArray(list.liked)) list.liked = Object.fromEntries(list.liked.map((id) => [id, true]))
    list.liked ??= {}
    list.at ??= {}
  }
  for (const profile of Object.values(data.profiles)) {
    for (const key of LEGACY_PROFILE_KEYS) delete profile[key]
  }
  if (DEMO) seedDemoPeople(data)
  return data
}

const db = load()

function persist() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(db))
  } catch {
    // Storage blocked: keep working in memory for this page.
  }
}

// -- who is asking --------------------------------------------------------------

/** The mock's ADMIN_EMAILS: "admin..." addresses are admins, unless an admin changed that. */
function roleOf(email) {
  return db.roles[email] ?? (email.startsWith('admin') ? 'admin' : 'user')
}

/** The users table as User rows, oldest first. Ids are insertion order, like a SERIAL column. */
function userRows() {
  return Object.keys(db.users).map((email, i) => ({
    id: i + 1,
    email,
    // Accounts made before usernames existed fall back to the email's local part,
    // the same shape migration 0018 backfills with.
    username: db.usernames[email] ?? email.split('@')[0].replace(/[^a-z0-9_]/g, '').slice(0, 20),
    role: roleOf(email),
    onboarded: Object.hasOwn(db.onboarded, email),
  }))
}

const isDemoPerson = (email) => DEMO_PEOPLE.some((person) => person.email === email)

/** An account's first call in a demo: maya becomes a friend and theo's request arrives.
 *  Once per account, so unfriending maya sticks. */
function meetDemoPeople(email) {
  if (!DEMO || db.demo[email] || isDemoPerson(email)) return
  db.demo[email] = true
  for (const person of DEMO_PEOPLE) {
    if (db.usernames[person.email] !== person.username) continue // never seeded: the name was taken
    db.friendships[pairKey(email, person.email)] ??= { status: person.friendship, requested_by: person.email }
  }
  persist()
}

/** The signed-in account. 401 when nobody is signed in or the account does not exist. */
function currentUser() {
  const email = getToken() && getEmail()
  const user = email && userRows().find((u) => u.email === email)
  if (!user) throw new ApiError(401, 'Not signed in.')
  meetDemoPeople(user.email)
  return user
}

/** The signed-in admin. 403, never 401, for a signed-in user without the role. */
function requireAdmin() {
  const user = currentUser()
  if (user.role !== 'admin') throw new ApiError(403, 'Admin access required')
  return user
}

/** The signed-in user's saved, hidden, and liked events. 401 when nobody is signed in. */
function currentList() {
  const { email } = currentUser()
  db.lists[email] ??= { rsvps: {}, hidden: [], liked: {}, at: {} }
  return db.lists[email]
}

function checkCredentials(email, password) {
  if (!email.includes('@')) throw new ApiError(422, 'Enter a valid email address.')
  if (password.length < 8) throw new ApiError(422, 'Password must be at least 8 characters.')
}

// -- events ---------------------------------------------------------------------

/** Every stored row: the fixtures, then the events added by hand. */
const allRows = () => [...fixtureRows, ...db.admin.manual]

function rowOr404(id) {
  const row = allRows().find((r) => r.id === Number(id))
  if (!row) throw new ApiError(404, 'No event with this id.')
  return row
}

/** A row with the admin's overrides applied: the backend's events_effective view. A
 *  key that is present wins, even when its value is null. */
const effective = (row) => ({ ...row, ...(db.admin.overrides[row.id] ?? {}) })
const isHidden = (id) => db.admin.hidden.includes(id)
const duplicateOf = (id) => db.admin.duplicates[id] ?? null
const hasOverrides = (id) => Object.keys(db.admin.overrides[id] ?? {}).length > 0
/** Not over yet. An event with no end time is over once it starts. */
const isUpcoming = (e, now = Date.now()) => Date.parse(e.end_time ?? e.start_time) >= now

/** A row as users see it (events_effective), with its taxonomy tags, its moderation
 *  flags, and its bag: the slugs the ranking scores (ranking.bag_of_row; an
 *  aggregator's source is not one). */
function view(row) {
  const e = effective(row)
  const tagged = taxonomyTags(e)
  return {
    ...e,
    ...tagged,
    hidden: isHidden(row.id),
    duplicate_of: duplicateOf(row.id),
    bag: [...new Set([...tagged.categories, ...tagged.subcategories, ...tagged.general_tags, ...tagged.keywords,
      SOURCE_PREFIX + e.source_id])].filter(inVocabulary),
  }
}

/** What the feed may show this user: visible, upcoming, and not turned down. */
const showable = (e, list, now) => !e.hidden && e.duplicate_of === null && isUpcoming(e, now) && !list.hidden.includes(e.id)
const isSaved = (id, list) => Boolean(list.rsvps[id] || list.liked[id])

// -- one card per event: twins (db.twins) ----------------------------------------
//
// Two listings are twins when they start at the same moment and their titles say the
// same thing: equal (case, punctuation and "&" aside), or one inside the other (at least
// three words and 15 characters), or nearly the same words (Jaccard 0.8, four words each).
// Every list shows one copy: the one the user decided on (saved or hearted, then turned
// down, so a Not for me on either copy hides both), else a specific source over the
// Gazette (AGGREGATOR_SOURCES), else the lowest id.
const TWIN_MIN_WORDS = 3
const TWIN_MIN_CHARS = 15
const TWIN_JACCARD = 0.8
const TWIN_JACCARD_WORDS = 4

/** A title as its words, for comparing listings (db.title_words). */
const titleWords = (title) => (title ?? '').toLowerCase().replaceAll('&', ' and ').match(/[\p{L}\p{N}]+/gu) ?? []

/** Whether two titles (titleWords) name one event, given that they start together (db.same_listing). */
function sameListing(a, b) {
  if (!a.length || !b.length) return false
  if (a.join(' ') === b.join(' ')) return true
  const [shorter, longer] = a.length <= b.length ? [a, b] : [b, a]
  if (shorter.length >= TWIN_MIN_WORDS && shorter.join(' ').length >= TWIN_MIN_CHARS
    && ` ${longer.join(' ')} `.includes(` ${shorter.join(' ')} `)) return true
  const sa = new Set(a)
  const sb = new Set(b)
  const both = [...sa].filter((w) => sb.has(w)).length
  return Math.min(sa.size, sb.size) >= TWIN_JACCARD_WORDS && both / (sa.size + sb.size - both) >= TWIN_JACCARD
}

/** The copy a list shows first, as a sort key (db._keep_order). */
const keepKey = (e, list) => [isSaved(e.id, list) ? 0 : 1, list.hidden.includes(e.id) ? 0 : 1,
  AGGREGATOR_SOURCES.has(e.source_id) ? 1 : 0, e.id]
const keepFirst = (list) => (a, b) => {
  const ka = keepKey(a, list)
  const kb = keepKey(b, list)
  return ka.reduce((d, x, i) => d || x - kb[i], 0)
}

/**
 * The twins among `rows` as this user sees them (db.twins): `kept` maps each dropped copy
 * to the copy shown instead; `decided` holds the copies in a group the user decided on
 * (saved, hearted or turned down).
 */
function twinsOf(rows, list) {
  const kept = new Map()
  const decided = new Set()
  const byStart = new Map()
  for (const e of rows) {
    const start = Date.parse(e.start_time)
    byStart.set(start, [...(byStart.get(start) ?? []), e])
  }
  for (const bucket of byStart.values()) {
    if (bucket.length < 2) continue
    const words = bucket.map((e) => titleWords(e.title))
    const parent = bucket.map((_, i) => i)
    const root = (i) => (parent[i] === i ? i : (parent[i] = root(parent[i])))
    for (let i = 0; i < bucket.length; i += 1) {
      for (let j = i + 1; j < bucket.length; j += 1) if (sameListing(words[i], words[j])) parent[root(j)] = root(i)
    }
    const groups = new Map()
    bucket.forEach((e, i) => groups.set(root(i), [...(groups.get(root(i)) ?? []), e]))
    for (const group of groups.values()) {
      if (group.length < 2) continue
      const [keep] = [...group].sort(keepFirst(list))
      for (const e of group) {
        if (e !== keep) kept.set(e.id, keep.id)
        if (isSaved(e.id, list) || list.hidden.includes(e.id)) decided.add(e.id)
      }
    }
  }
  return { kept, decided }
}

/** The upcoming, visible rows (as users see them): what twins are found among. */
const listedRows = (now) => allRows().map(view).filter((e) => !e.hidden && e.duplicate_of === null && isUpcoming(e, now))

/** db.feed_rows: the rows the feed may show this user (`keep` narrows them, a filter),
 *  one copy of each event. Twins are found over every row the filter allows. */
function feedRows(rk, list, keep = () => true) {
  const candidates = rk.rows.filter((e) => !e.hidden && e.duplicate_of === null && isUpcoming(e, rk.now) && keep(e))
  const { kept } = twinsOf(candidates, list)
  return candidates.filter((e) => !kept.has(e.id) && !list.hidden.includes(e.id))
}

/**
 * A row as users see it -> EventCard (contracts/openapi.yaml), as to_event_card() in
 * backend/app/main.py builds it. `score`, `match` and `reasons` are the ranked feed's.
 */
function toEventCard(e) {
  return {
    id: e.id,
    title: e.title,
    description: e.description,
    category: e.categories[0] ?? e.category,
    start_time: e.start_time,
    end_time: e.end_time,
    location_name: e.location_name,
    location_address: e.location_address,
    location_lat: e.location_lat,
    location_lng: e.location_lng,
    image_url: e.image_url,
    source_id: e.source_id,
    source_url: e.source_url,
    rsvp_url: e.rsvp_url,
    tags: e.tags,
    going_count: 0, // withStatus fills in the real count, the friends and the user's state
    friends_going: [],
    rsvp_status: 'none',
    liked: false,
    categories: e.categories,
    subcategories: e.subcategories,
    general_tags: e.general_tags,
    keywords: e.keywords,
    score: null,
    match: null,
    reason: null,
    reasons: [],
  }
}

/** Row -> AdminEvent (contracts/openapi.yaml). Mirrors to_admin_event() in backend/app/main.py. */
function toAdminEvent(row) {
  const overrides = db.admin.overrides[row.id] ?? {}
  const lists = Object.values(db.lists)
  const tagged = view(row)
  return {
    ...effective(row),
    categories: tagged.categories,
    subcategories: tagged.subcategories,
    general_tags: tagged.general_tags,
    keywords: tagged.keywords,
    tag_overrides: { add: [], remove: [] }, // the mock has no tag editing
    enriched_at: null,
    enriched_model: null,
    hidden: isHidden(row.id),
    duplicate_of: duplicateOf(row.id),
    overrides,
    // The scraped value behind each override, so the UI can show what changed.
    scraped: Object.fromEntries(Object.keys(overrides).map((field) => [field, row[field]])),
    admin_updated_at: db.admin.updated[row.id] ?? null,
    stats: {
      likes: lists.filter((l) => l.liked[row.id]).length,
      dislikes: lists.filter((l) => l.hidden.includes(row.id)).length,
      rsvps: lists.filter((l) => l.rsvps[row.id]).length,
    },
  }
}

/** The per-user fields of an EventCard: the list status, and the ♥ Interested heart (liked),
 *  plus the headcount, which is the same for everyone. The mock keeps one list per
 *  account, so the count is how many of them say `going`. */
const goingCount = (eventId) =>
  Object.values(db.lists).filter((l) => l.rsvps?.[eventId] === 'going').length

const withStatus = (card, list) => ({
  ...card,
  rsvp_status: list.rsvps[card.id] ?? 'none',
  liked: Boolean(list.liked[card.id]),
  going_count: goingCount(card.id),
  friends_going: friendsGoing(card.id),
})

/** The caller's friends who are going, as the backend's lateral join returns them. */
function friendsGoing(eventId) {
  const email = getToken() && getEmail()
  if (!email) return []
  return friendEmails(email)
    .filter((other) => db.lists[other]?.rsvps?.[eventId] === 'going')
    .map(asFriend)
    .filter(Boolean)
    .sort((a, b) => a.username.localeCompare(b.username))
}

/** Record that an admin touched an event, and save. */
function touch(id) {
  db.admin.updated[id] = new Date().toISOString()
  persist()
}

/** What event.schema.json would say about a record. 422 with FastAPI-shaped entries. */
function validateEvent(record) {
  const errors = []
  const bad = (field, msg) => errors.push({ loc: ['body', field], msg })
  const isUrl = (v) => typeof v === 'string' && /^[a-z][a-z0-9+.-]*:\S+$/i.test(v)
  const isTime = (v) => typeof v === 'string' && !Number.isNaN(Date.parse(v))

  if (typeof record.title !== 'string' || record.title.trim() === '') bad('title', 'title must be a non-empty string')
  if (!isTime(record.start_time)) bad('start_time', 'start_time must be an ISO 8601 date-time')
  if (record.end_time != null && !isTime(record.end_time)) bad('end_time', 'end_time must be an ISO 8601 date-time or null')
  if (record.description != null && typeof record.description !== 'string') bad('description', 'description must be a string')
  if (record.category != null && !HINT_CATEGORIES.includes(record.category)) {
    bad('category', `category must be one of ${HINT_CATEGORIES.join(', ')}`)
  }
  for (const [field, limit] of [['location_lat', 90], ['location_lng', 180]]) {
    const v = record[field]
    if (v != null && (typeof v !== 'number' || Number.isNaN(v) || Math.abs(v) > limit)) {
      bad(field, `${field} must be a number between -${limit} and ${limit}`)
    }
  }
  if (!isUrl(record.source_url)) bad('source_url', 'source_url must be a URL')
  for (const field of ['image_url', 'rsvp_url']) {
    if (record[field] != null && !isUrl(record[field])) bad(field, `${field} must be a URL or null`)
  }
  if (errors.length) throw new ApiError(422, errors)
}

/** 422 for keys the body may not carry, like the backend's `extra="forbid"`. */
function rejectUnknownKeys(body) {
  const unknown = Object.keys(body).filter((key) => !EDITABLE.includes(key))
  if (unknown.length) {
    throw new ApiError(422, unknown.map((key) => ({ loc: ['body', key], msg: 'Extra inputs are not permitted' })))
  }
}

// -- the ranking: a small Pecking Order -----------------------------------------
//
// recommender/pecking.py in miniature. A user's taste for a tag is the outcomes behind
// it (theirs, their stated picks, and the crowd's in place of `K` imaginary ones),
// damped by how common the tag is: a tag on most events (in person) says little about
// a taste, which the backend learns from looks and its co-occurrence discount and the
// mock reads off the catalogue. An event's score is the 2-norm of its tags' tastes
// (likes and dislikes apart; general tags and format subcategories at half, an
// aggregator's source not a tag at all), plus the clock, the friends going and an
// audience that is not the user's, and it is split into exact terms the way
// pecking.attribution splits it, so the reasons add up.

const K = 3 // imaginary neutral outcomes behind each taste (pecking Knobs.k)
const TAU = 0.1 // tastes smaller than this are noise
// Imaginary indifferent students behind the crowd's taste, so one enthusiast is not
// "popular": with two demo people, only what both lean toward clears the noise cut.
const CROWD_K = 20
const LADDER = { going: 2, interested: 1, liked: 1, disliked: -2 }
const STATED_MORE = 1
const STATED_LESS = -1
const TIME_WEIGHT = 0.2 // the clock's say for an event starting now, fading by e every 7 days
const TIME_SCALE_DAYS = 7
const FRIEND_WEIGHT = 0.35 // friends_bonus = 0.35 * (1 - e^-n), n friends going
const SURE_LIKE = 0.9 // "You like" needs about one heart or save on the tag
const SURE_OFTEN = 1.8 // and "You often pass on" about two Not for me's
const SHOWN_SHARE = 0.1 // reasons under a tenth of the card's strongest are left out
const MAX_PULLING = 4
const MAX_HOLDING = 2
// match tiers (openapi EventCard.match): absolute floors, and the share of the user's
// undecided events each tier may hold, as integer arithmetic: ceil(0.35 * 20) in floats is 8.
const TOP_FLOOR = 0.2
const GOOD_FLOOR = 0.05
const LOW_CEILING = -0.2
// pecking.explore_slots: every fifth of the first thirty cards is a newcomer's, and a
// category is new while the user's evidence for it gives under this confidence.
const EXPLORE_EVERY = 5
const EXPLORE_DEPTH = 30
const UNKNOWN_BELOW = 0.3
const PROFILE_MORE_FIELDS = ['categories', 'subcategories', 'tags', 'sources']
const PROFILE_LESS_FIELDS = PROFILE_MORE_FIELDS.map((field) => `less_${field}`)
// A general tag (format, access, perks, audience, timing) and a subcategory that names a
// format rather than a subject count at half their taste in a score (ranking.Weighted,
// MODIFIER_WEIGHT, FORMAT_WEIGHT): they say how an event runs, not what it is about.
const MODIFIER_WEIGHT = 0.5
const FORMAT_SUBCATEGORIES = new Set(['lecture', 'seminar-colloquium', 'panel-discussion', 'workshop-training', 'conference-symposium'])
const weightOf = (tag) => (VOCAB.get(tag)?.kind === 'tag' || FORMAT_SUBCATEGORIES.has(tag) ? MODIFIER_WEIGHT : 1)
// Who the user said they are (the quiz's "I'm a…") against an event aimed at someone else
// (ranking.AUDIENCE_WHO, AIMED_AT_OTHERS): such a card loses AUDIENCE_PENALTY points, says
// so, and is never a top pick or good match, unless the user's own saves are on such events.
const AUDIENCE_WHO = new Set(['undergrads', 'grad-students', 'faculty-staff', 'alumni'])
const AIMED_AT_OTHERS = ['families-kids']
const AUDIENCE_PENALTY = 0.5
// The crowd's slot ("Popular on campus") takes only an event at least this many people
// saved; the newcomer slot only a category with at least this many cards left; neither a
// poor match (match score at or below LOW_CEILING) nor a card a less_ pick holds
// (ranking.POPULAR_MIN_SAVES, EXPLORE_MIN_EVENTS).
const POPULAR_MIN_SAVES = 3
const EXPLORE_MIN_EVENTS = 3

const round9 = (x) => Math.round(x * 1e9) / 1e9

// What each reason says (ranking.PART_DETAIL).
const DETAIL = {
  forYou: 'From your hearts and saves, and from the cards you lingered on or passed.',
  forYouThin: 'A first guess from the few cards like this you spent time on. A heart tells the feed more than a look.',
  popular: 'What students here tend to save, standing in while your own history says little.',
  heldBackOwn: 'From the cards like this that you passed on or turned down.',
  heldBackThin: 'A first guess from the few cards like this you passed on. Not for me counts more than a pass.',
  heldBackLooks: 'From the cards like this you saw and left alone. Looking counts a little; Not for me counts more.',
  heldBackCrowd: 'Students here rarely save these, and your own history does not say otherwise.',
  soon: 'Sooner events rank a little higher; the lift fades over about a week.',
  far: 'Events more than a month away rank a little lower until they come closer.',
  profile: 'From your profile',
  forYouProfile: 'From your profile and your hearts and saves.',
  heldBackProfile: 'From your profile and the cards like this that you passed on or turned down.',
  audience: 'From your profile: you said who you are, and this is aimed at someone else.',
  friends: "Friends see each other's Going. Events your friends are going to rank a little higher.",
  explore: 'Every few cards, the feed shows a kind of event you have not said much about yet, so it can notice a new interest.',
  popularSlot: 'Every few cards, the feed shows what students here save most.',
}

/** A user's one outcome per event: the RSVP wins, else the latest interaction. */
function outcomes(list) {
  const out = new Map()
  for (const [id, status] of Object.entries(list.rsvps)) out.set(Number(id), LADDER[status])
  for (const id of Object.keys(list.liked)) if (!out.has(Number(id))) out.set(Number(id), LADDER.liked)
  for (const id of list.hidden) if (!out.has(Number(id))) out.set(Number(id), LADDER.disliked)
  return out
}

/** A profile's picks on one side as bag slugs: taxonomy slugs as they are, sources as
 *  source:<id>; an aggregator's source left out (ranking.profile_bag). */
function profileBag(profile, fields) {
  return fields.flatMap((field) =>
    (profile[field] ?? []).map((slug) => (field.endsWith('sources') ? SOURCE_PREFIX + slug : slug))).filter(inVocabulary)
}

/** Whether the profile states anything the ranking reads (an aggregator alone is not). */
const hasPicks = (profile) => profileBag(profile, PROFILE_MORE_FIELDS).length + profileBag(profile, PROFILE_LESS_FIELDS).length > 0

/**
 * One request's ranking: every stored row as users see it, and `taste(tag)`, the
 * caller's taste for a tag split into the shares the reasons need: own (decisions),
 * stated (profile picks, which never fade), crowd. `personalized` is
 * ranking.personalized: a pick, or an explicit decision (a heart, a save, a Not for me),
 * which here is any decision: the mock learns from no looks.
 */
function rankingFor(email, now = Date.now()) {
  const rows = allRows().map(view)
  const byId = new Map(rows.map((r) => [r.id, r]))
  const visible = rows.filter((r) => !r.hidden && r.duplicate_of === null)
  const carrying = new Map()
  for (const r of visible) for (const t of r.bag) carrying.set(t, (carrying.get(t) ?? 0) + 1)
  const damp = (t) => 1 - (visible.length ? (carrying.get(t) ?? 0) / visible.length : 0)

  const own = new Map()
  const stated = new Map()
  const crowdSums = new Map()
  // What the user said yes and no to, per tag (ranking.Habits, unfaded): what the
  // reasons' words rest on, "You like" on hearts and saves, "You often pass on" on Not for me's.
  const said = new Map()
  const bump = (map, tag, value) => {
    const [sum, n] = map.get(tag) ?? [0, 0]
    map.set(tag, [sum + value, n + 1])
  }
  for (const [who, list] of Object.entries(db.lists)) {
    for (const [id, value] of outcomes(list)) {
      const row = byId.get(id)
      if (!row) continue
      for (const t of row.bag) {
        bump(who === email ? own : crowdSums, t, value)
        if (who !== email) continue
        const habit = said.get(t) ?? { yes: 0, no: 0 }
        if (value > 0) habit.yes += 1
        else habit.no += 1
        said.set(t, habit)
      }
    }
  }
  const profile = db.profiles[email] ?? {}
  for (const t of profileBag(profile, PROFILE_MORE_FIELDS)) bump(stated, t, STATED_MORE)
  for (const t of profileBag(profile, PROFILE_LESS_FIELDS)) bump(stated, t, STATED_LESS)
  const crowdMean = (t) => {
    const [sum, n] = crowdSums.get(t) ?? [0, 0]
    return sum / (n + CROWD_K)
  }

  const cache = new Map()
  function taste(t) {
    let parts = cache.get(t)
    if (!parts) {
      const [o, n] = own.get(t) ?? [0, 0]
      const [s, sn] = stated.get(t) ?? [0, 0]
      const d = damp(t)
      const den = n + sn + K
      const { yes = 0, no = 0 } = said.get(t) ?? {}
      parts = { own: (d * o) / den, stated: (d * s) / den, crowd: (d * K * crowdMean(t)) / den, yes, no }
      parts.value = parts.own + parts.stated + parts.crowd
      cache.set(t, parts)
    }
    return parts
  }
  /** The crowd's own taste for a tag, damped like everything else. */
  const crowdTaste = (t) => damp(t) * crowdMean(t)
  /** How well the ranking knows a category, for exploration: fully when the profile
   *  names it, either way (the user said what they think); else the confidence of the
   *  user's own decisions on it (Tastes.familiarity, which the mock does not fade). */
  const named = new Set([...(profile.categories ?? []), ...(profile.less_categories ?? [])])
  const familiarity = (t) => {
    if (named.has(t)) return 1
    const n = own.get(t)?.[1] ?? 0
    return n / (n + K)
  }
  return {
    email, now, rows, byId, own, stated, crowdSums, damp, taste, crowdTaste, familiarity, profile,
    personalized: own.size > 0 || hasPicks(profile),
    less: new Set(profileBag(profile, PROFILE_LESS_FIELDS)),
    who: new Set((profile.tags ?? []).filter((t) => AUDIENCE_WHO.has(t))),
  }
}

/** The clock's term (pecking.time_bonus): 0.2 for an event starting now or under way. */
function timeBonus(startIso, now) {
  const days = Math.max(0, (Date.parse(startIso) - now) / DAY_MS)
  return TIME_WEIGHT * Math.exp(-days / TIME_SCALE_DAYS)
}

// The horizon (ranking.horizon_penalty): an event more than 30 days out loses up to 0.3
// points, taken from the clock's term, so a strong taste does not put a talk three months
// away near the top. match_score leaves the clock out, so its tier stays.
const HORIZON_DAYS = 30
const HORIZON_WEIGHT = 0.3
const HORIZON_SCALE_DAYS = 30

function horizonPenalty(startIso, now) {
  const days = (Date.parse(startIso) - now) / DAY_MS - HORIZON_DAYS
  return days > 0 ? HORIZON_WEIGHT * (1 - Math.exp(-days / HORIZON_SCALE_DAYS)) : 0
}

/** A taste at the size a score counts it (ranking.Weighted): every share times the tag's weight. */
function weighted(parts, w) {
  if (w === 1) return parts
  return { ...parts, value: parts.value * w, own: parts.own * w, stated: parts.stated * w, crowd: parts.crowd * w }
}

/** The audience tag an event is aimed at instead of the user, or null (ranking._aimed_elsewhere):
 *  the user said who they are, the event names none of it, and their own saves do not say
 *  they want such events anyway. */
function aimedElsewhere(rk, bag) {
  if (rk.who.size === 0 || bag.some((t) => rk.who.has(t))) return null
  return AIMED_AT_OTHERS.find((t) => bag.includes(t) && rk.taste(t).yes < SURE_LIKE) ?? null
}

/**
 * One event's score, term by term (pecking.attribution): each counted tag's exact share
 * of the 2-norm (general tags and format subcategories at half their taste), the clock,
 * the friends going, and an audience that is not the user's. The terms sum to `score`;
 * `match_score` is the same without the clock, what the match tiers rank. `held` are the
 * tags that keep the card out of the top tiers: a less_ pick the user's own hearts and
 * saves do not overrule, and an audience that is not theirs.
 */
function scoreOf(rk, row, friends) {
  const kept = row.bag.map((tag) => [tag, weighted(rk.taste(tag), weightOf(tag))]).filter(([, p]) => Math.abs(p.value) >= TAU)
  kept.sort(([ta, a], [tb, b]) => Math.abs(b.value) - Math.abs(a.value) || (ta < tb ? -1 : 1))
  const terms = []
  for (const sign of [1, -1]) {
    const group = kept.filter(([, p]) => Math.sign(p.value) === sign)
    const norm = Math.sqrt(group.reduce((sum, [, p]) => sum + p.value ** 2, 0))
    if (norm <= 1e-12) continue
    for (const [tag, p] of group) {
      const share = Math.abs(p.value) / norm
      terms.push({
        part: 'taste', tag, value: p.value * share, own: p.own * share, stated: p.stated * share,
        crowd: p.crowd * share, yes: p.yes, no: p.no,
      })
    }
  }
  // The clock: its bonus, less the horizon's penalty for an event far off.
  const time = timeBonus(row.start_time, rk.now) - horizonPenalty(row.start_time, rk.now)
  if (Math.abs(time) > 1e-12) terms.push({ part: 'time', value: time })
  if (friends.length > 0) terms.push({ part: 'friends', value: FRIEND_WEIGHT * (1 - Math.exp(-friends.length)) })
  const aimed = aimedElsewhere(rk, row.bag)
  if (aimed) terms.push({ part: 'audience', tag: aimed, value: -AUDIENCE_PENALTY })
  const held = row.bag.filter((t) => rk.less.has(t) && rk.taste(t).yes < SURE_LIKE)
  if (aimed) held.push(aimed)
  const score = round9(terms.reduce((sum, t) => sum + t.value, 0))
  return { terms, score, match_score: round9(score - time), held }
}

const reasonOf = (kind, label, detail, tags = [], weight = null, count = null) => ({
  kind, label, summary: label, detail, tags, count, weight: weight === null ? null : Math.round(weight * 1e4) / 1e4,
})

/** The horizon's term in words (ranking._far_off): "Starts in 6 weeks", "Starts in about 3 months". */
function farOff(startIso, now) {
  const days = (Date.parse(startIso) - now) / DAY_MS
  return days < 56 ? `Starts in ${Math.round(days / 7)} weeks` : `Starts in about ${Math.round(days / 30.4)} months`
}

/** The clock's term in words, by New York's calendar (ranking._starts): "Starts in 3
 *  hours" later today ("Starts within the hour" under one), then "Starts tomorrow",
 *  "Starts in 4 days". */
function startsIn(startIso, now) {
  const start = Date.parse(startIso)
  const hours = (start - now) / HOUR_MS
  if (hours <= 0) return 'Happening now'
  const days = Math.round((Date.parse(`${nyDay(start)}T00:00:00Z`) - Date.parse(`${nyDay(now)}T00:00:00Z`)) / (24 * HOUR_MS))
  if (days <= 0) {
    if (hours < 1) return 'Starts within the hour'
    const whole = Math.floor(hours)
    return `Starts in ${whole} ${whole === 1 ? 'hour' : 'hours'}`
  }
  return days === 1 ? 'Starts tomorrow' : `Starts in ${days} days`
}

/** "@maya is going", "@maya and @sam are going", "@maya and 2 friends are going"
 *  (ranking._friends_going): usernames with their @, as the card's own friends line
 *  (format.js friendsGoingText) writes them. */
function friendsLabel(friends) {
  const names = friends.map((f) => `@${f.username}`)
  if (names.length === 1) return `${names[0]} is going`
  if (names.length === 2) return `${names[0]} and ${names[1]} are going`
  return `${names[0]} and ${names.length - 1} friends are going`
}

/** One taste term in words (ranking.explain): the user's pick, their own taste, or the
 *  crowd's, whichever share leads, worded as sure as the history behind it and of its
 *  kind: "You like" only on hearts and saves, "You often pass on" only on Not for me's. */
function tasteReason(term) {
  const { tag, value, own, stated, crowd, yes, no } = term
  const what = attribute(tag)
  const mine = own + stated
  // The profile pushes this term the way it points: it is the profile's when the picks
  // say most of it, and also when the user's own decisions on it are too few to speak for
  // them (ranking._term_reason), so a less_ pick never hides behind a first pass.
  const asks = stated * value > 0
  const isStated = asks && Math.abs(stated) >= 0.5 * Math.abs(mine)
  if (asks && (isStated || (value > 0 && yes < SURE_LIKE) || (value < 0 && no < SURE_OFTEN))) {
    // "You asked for events for grad students", as "You asked for fewer" words it (ranking.explain).
    const label = value > 0 ? `You asked for ${what}` : `You asked for fewer ${what}`
    return reasonOf('profile', label, DETAIL.profile, [tag], value)
  }
  const ownLed = Math.abs(mine) >= Math.abs(crowd)
  if (value > 0 && !ownLed) return reasonOf('popular', `Popular here: ${what}`, DETAIL.popular, [tag], value)
  // The mock records decisions only (no looks), so the backend's "You've been looking at"
  // never comes up, and "You've scrolled past" only for a term with no Not for me behind it.
  if (value > 0) {
    return yes >= SURE_LIKE
      ? reasonOf('for-you', `You like ${what}`, asks ? DETAIL.forYouProfile : DETAIL.forYou, [tag], value)
      : reasonOf('for-you', `You've shown some interest in ${what}`, DETAIL.forYouThin, [tag], value)
  }
  if (!ownLed) return reasonOf('held-back', `Rarely saved here: ${what}`, DETAIL.heldBackCrowd, [tag], value)
  if (no >= SURE_OFTEN) return reasonOf('held-back', `You often pass on ${what}`, asks ? DETAIL.heldBackProfile : DETAIL.heldBackOwn, [tag], value)
  return no > 0
    ? reasonOf('held-back', `You've passed over ${what}`, DETAIL.heldBackThin, [tag], value)
    : reasonOf('held-back', `You've scrolled past ${what}`, DETAIL.heldBackLooks, [tag], value)
}

/** What the profile holds back (ranking.explain's `said`): a term a less_ pick lowers, and
 *  an audience that is not the user's. Always listed, first among what holds the card
 *  back, however small: a card that does not say so reads as if the ask was ignored. */
const saidByProfile = (term) => (term.part === 'taste' && term.value < 0 && term.stated < 0) || term.part === 'audience'

/** A card's reasons: its terms in words, strongest pull first, then what holds it back. */
function explain(terms, row, now, friends) {
  const rows = []
  for (const term of terms) {
    let reason = null
    if (term.part === 'taste') reason = tasteReason(term)
    else if (term.part === 'time' && term.value < 0) reason = reasonOf('soon', farOff(row.start_time, now), DETAIL.far, [], term.value)
    else if (term.part === 'time') reason = reasonOf('soon', startsIn(row.start_time, now), DETAIL.soon, [], term.value)
    else if (term.part === 'friends') reason = reasonOf('friends', friendsLabel(friends), DETAIL.friends, [], term.value, friends.length)
    else if (term.part === 'audience') {
      reason = reasonOf('profile', `Aimed at ${attribute(term.tag).replace(/^events for /, '')}`, DETAIL.audience, [term.tag], term.value)
    }
    if (reason) rows.push({ reason, said: saidByProfile(term) })
  }
  const strongest = Math.max(0, ...rows.map((r) => Math.abs(r.reason.weight)))
  const shown = rows.filter((r) => Math.abs(r.reason.weight) >= SHOWN_SHARE * strongest || (r.reason.weight < 0 && r.said))
  const pulling = shown.filter((r) => r.reason.weight > 0).sort((a, b) => b.reason.weight - a.reason.weight).slice(0, MAX_PULLING)
  const holding = shown.filter((r) => r.reason.weight < 0)
    .sort((a, b) => Number(!a.said) - Number(!b.said) || a.reason.weight - b.reason.weight).slice(0, MAX_HOLDING)
  return [...pulling, ...holding].map((r) => r.reason)
}

/** EventCard.reason: what placed the card, the exploration pass or its strongest pull. */
function headlineKind(reasons) {
  const first = reasons[0]
  return first && (first.weight === null || first.weight > 0) ? first.kind : null
}

/** Every row scored for the caller, with its reasons (ranking.score_rows, no exploration). */
function scoreRows(rk, rows, list) {
  return rows.map((row) => {
    const friends = friendsGoing(row.id)
    const scored = scoreOf(rk, row, friends)
    return { row, friends, ...scored, reasons: explain(scored.terms, row, rk.now, friends), decided: isSaved(row.id, list) }
  })
}

const byScore = (a, b) => b.score - a.score || byStartTime(a.row, b.row)

/** Where a card stands for its tier (ranking.match_key): its match score, then its whole
 *  score, so equal fits go sooner first and a tier holds its share and no more. */
const matchKey = (s) => [s.match_score, s.score]
const compareKeys = (a, b) => a[0] - b[0] || a[1] - b[1]

/** The match tier function over a user's upcoming feed rows (openapi EventCard.match;
 *  ranking.match_thresholds, match_tier): the k-th best undecided key for top (10%, at
 *  least 3) and good (35%), the last standing in for a k past the end; the k-th worst for
 *  low (at most 25%). Each tier also needs its floor: top above 0.20, good above 0.05,
 *  low below -0.20. Takes a scored row. */
function matchTiers(scored) {
  const undecided = scored.filter((s) => !s.decided)
  const desc = (a, b) => compareKeys(b, a)
  const best = undecided.map(matchKey).sort(desc)
  // A card a less_ pick (or another audience) holds is at best fair: top and good are
  // sized from the whole feed and filled from the rest (ranking.match_thresholds' `held`).
  const free = undecided.filter((s) => s.held.length === 0).map(matchKey).sort(desc)
  const n = best.length
  const at = (k) => (n === 0 ? [-Infinity, -Infinity] : free.length === 0 ? [Infinity, Infinity] : free[Math.min(k, free.length) - 1])
  const top = at(Math.max(3, Math.ceil(n / 10)))
  const good = at(Math.max(1, Math.ceil((35 * n) / 100)))
  // With no undecided card at all the floors alone decide, as for top and good.
  const low = n === 0 ? [Infinity, Infinity] : best[n - Math.ceil((25 * n) / 100)]
  return (s) => {
    const key = matchKey(s)
    const held = s.held.length > 0
    if (!held && compareKeys(key, top) >= 0 && key[0] > TOP_FLOOR) return 'top'
    if (!held && compareKeys(key, good) >= 0 && key[0] > GOOD_FLOOR) return 'good'
    if (compareKeys(key, low) <= 0 && key[0] < LOW_CEILING) return 'low'
    return 'fair'
  }
}

/** The crowd's score for a card: the 2-norm of the crowd's tastes for its tags. */
function crowdScore(rk, row) {
  return Math.sqrt(row.bag.map((t) => rk.crowdTaste(t) * weightOf(t)).filter((a) => a >= TAU).reduce((sum, a) => sum + a * a, 0))
}

/** How many people saved an event (ranking.popularity): a Going or Maybe, or a heart, each person once. */
const savesOf = (id) => Object.values(db.lists).filter((list) => isSaved(id, list)).length

const people = (n) => (n === 1 ? '1 person' : `${n} people`)

/**
 * The exploration pass for a user with history (pecking.explore_slots): every fifth card
 * of the first thirty goes to a newcomer, the slots alternating between the best card of
 * the category the user's history knows least (a category not shown yet, known under
 * UNKNOWN_BELOW) and, once there is a crowd, the crowd's best remaining pick. A slot with
 * no such card is left to the ranking. A card a slot moved up two places or more says so
 * first, with no weight (ranking.ranked): it was placed there, not scored there.
 */
function exploreSlots(rk, ordered) {
  if (ordered.length <= EXPLORE_EVERY) return [...ordered]
  const before = new Map(ordered.map((s, i) => [s.row.id, i]))
  const remaining = [...ordered]
  const picks = []
  const seen = new Set()
  const hasCrowd = rk.crowdSums.size > 0
  // Neither slot takes a poor match or a card a less_ pick holds; the crowd's only an
  // event people saved, the newcomer's only a category with a few cards left.
  const welcome = (s) => s.match_score > LOW_CEILING && s.held.length === 0
  const sizes = new Map()
  for (const s of ordered) sizes.set(s.row.categories[0], (sizes.get(s.row.categories[0]) ?? 0) + 1)
  const saves = new Map(ordered.map((s) => [s.row.id, savesOf(s.row.id)]))
  let slots = 0
  while (remaining.length > 0) {
    const slot = picks.length
    let chosen = 0
    let kind = null
    if (slot < EXPLORE_DEPTH && (slot + 1) % EXPLORE_EVERY === 0) {
      slots += 1
      if (hasCrowd && slots % 2 === 0) {
        let best = null
        remaining.forEach((s, i) => {
          if (saves.get(s.row.id) < POPULAR_MIN_SAVES || !welcome(s)) return
          const score = crowdScore(rk, s.row)
          if (best === null || score > best.score) best = { score, i } // the first best, as Python's max
        })
        if (best) {
          chosen = best.i
          kind = 'popular'
        }
      } else {
        let best = null
        remaining.forEach((s, i) => {
          const category = s.row.categories[0]
          if (seen.has(category) || (sizes.get(category) ?? 0) < EXPLORE_MIN_EVENTS || !welcome(s)) return
          const known = rk.familiarity(category)
          if (known >= UNKNOWN_BELOW) return
          if (best === null || known < best.known) best = { known, i } // least known first, then rank
        })
        if (best) {
          chosen = best.i
          kind = 'explore'
        }
      }
    }
    const [picked] = remaining.splice(chosen, 1)
    const category = picked.row.categories[0]
    const moved = before.get(picked.row.id) - slot
    // A newcomer pick whose strongest pull is the user's own profile is not "something different".
    const pickedByProfile = picked.reasons[0]?.kind === 'profile'
    if (kind === 'popular' && moved >= 2) {
      const n = saves.get(picked.row.id)
      const first = reasonOf('popular', 'Popular on campus', `Saved by ${people(n)} here. Moved up ${moved} places. ${DETAIL.popularSlot}`, [], null, n)
      picks.push({ ...picked, reasons: [first, ...picked.reasons] })
    } else if (kind === 'explore' && moved >= 2 && !pickedByProfile) {
      const first = reasonOf('explore', 'Something different for you', `Moved up ${moved} places. ${DETAIL.explore}`, [category])
      picks.push({ ...picked, reasons: [first, ...picked.reasons] })
    } else picks.push(picked)
    seen.add(category)
  }
  return picks
}

/** The ranked order (ranking.ranked): score order, the exploration pass over undecided
 *  cards for a user with history, and decided cards back at their score's place. */
function rankedOrder(rk, scored) {
  const all = [...scored].sort(byScore)
  let ordered = all.filter((s) => !s.decided)
  if (rk.personalized) ordered = exploreSlots(rk, ordered)
  all.forEach((s, i) => {
    if (s.decided) ordered.splice(Math.min(i, ordered.length), 0, s)
  })
  return ordered
}

/** A scored row as a card with the user's state and its reasons. Only the ranked feed
 *  passes `match`; score and match stay null everywhere else. */
function scoredCard(s, list, { score = null, match = null } = {}) {
  return { ...withStatus(toEventCard(s.row), list), score, match, reasons: s.reasons, reason: headlineKind(s.reasons) }
}

// -- auth -----------------------------------------------------------------------

/** POST /auth/register */
export async function register(email, username, password) {
  await sleep()
  email = email.toLowerCase() // the backend treats emails case-insensitively
  username = String(username ?? '').trim().toLowerCase()
  checkCredentials(email, password)
  // The same rule as the backend (USERNAME_PATTERN in app/main.py) and the same
  // reserved list, so the mock refuses what the real API would refuse.
  if (!/^[a-z0-9_]{3,20}$/.test(username)) {
    throw new ApiError(422, 'Username must be 3 to 20 characters: lowercase letters, digits or underscore.')
  }
  if (RESERVED_USERNAMES.has(username)) throw new ApiError(422, 'That username is reserved')
  if (Object.hasOwn(db.users, email)) throw new ApiError(409, 'An account with this email already exists')
  if (Object.values(db.usernames).includes(username)) throw new ApiError(409, 'That username is taken')
  db.users[email] = password
  db.usernames[email] = username
  persist()
  return { token: `mock-token-for-${email}` }
}

// -- friends ---------------------------------------------------------------------
//
// The real backend keeps one row per pair; the mock keeps the same shape in
// db.friendships, keyed by the two emails joined with a space, lower first.

const pairKey = (a, b) => (a < b ? `${a} ${b}` : `${b} ${a}`)

function friendEmails(email) {
  return Object.entries(db.friendships)
    .filter(([key, f]) => f.status === 'accepted' && key.split(' ').includes(email))
    .map(([key]) => key.split(' ').find((e) => e !== email))
}

const asFriend = (email) => {
  const rows = userRows()
  const row = rows.find((u) => u.email === email)
  return row ? { id: row.id, username: row.username } : null
}

/** Pending requests the other person sent, waiting on this user. */
const incomingRequests = (email) =>
  Object.entries(db.friendships).filter(([key, f]) =>
    f.status === 'pending' && f.requested_by !== email && key.split(' ').includes(email)).length

/** GET /users/search */
export async function searchUsers(q) {
  await sleep()
  const me = currentUser()
  const prefix = String(q ?? '').trim().toLowerCase()
  return userRows()
    .filter((u) => u.email !== me.email && u.username.startsWith(prefix))
    .map((u) => {
      const f = db.friendships[pairKey(me.email, u.email)]
      return {
        id: u.id,
        username: u.username,
        friendship: f?.status ?? 'none',
        direction: f ? (f.requested_by === me.email ? 'outgoing' : 'incoming') : null,
      }
    })
}

/** GET /friends */
export async function getFriends() {
  await sleep()
  const me = currentUser()
  return friendEmails(me.email).map(asFriend).filter(Boolean).sort((a, b) => a.username.localeCompare(b.username))
}

/** GET /friends/requests */
export async function getFriendRequests() {
  await sleep()
  const me = currentUser()
  const out = { incoming: [], outgoing: [] }
  for (const [key, f] of Object.entries(db.friendships)) {
    const emails = key.split(' ')
    if (f.status !== 'pending' || !emails.includes(me.email)) continue
    const them = asFriend(emails.find((e) => e !== me.email))
    if (them) out[f.requested_by === me.email ? 'outgoing' : 'incoming'].push(them)
  }
  return out
}

/** POST /friends/{username}: ask, or accept when they already asked. */
export async function addFriend(username) {
  await sleep()
  const me = currentUser()
  const them = userRows().find((u) => u.username === String(username).toLowerCase())
  if (!them) throw new ApiError(404, 'No account with this username')
  if (them.email === me.email) throw new ApiError(422, 'You cannot add yourself')

  const key = pairKey(me.email, them.email)
  const existing = db.friendships[key]
  if (!existing) {
    db.friendships[key] = { status: 'pending', requested_by: me.email }
    persist()
    return { username: them.username, status: 'pending' }
  }
  if (existing.status === 'accepted') throw new ApiError(409, "You're already friends")
  if (existing.requested_by === me.email) throw new ApiError(409, 'You already asked them')
  existing.status = 'accepted'
  persist()
  return { username: them.username, status: 'accepted' }
}

/** DELETE /friends/{username}: unfriend, decline or cancel. */
export async function removeFriend(username) {
  await sleep()
  const me = currentUser()
  const them = userRows().find((u) => u.username === String(username).toLowerCase())
  if (!them) throw new ApiError(404, 'No account with this username')
  delete db.friendships[pairKey(me.email, them.email)]
  persist()
  return null
}

/** GET /friends/plans: upcoming, visible events an accepted friend is going to, soonest
 *  first, each with the caller's own state. A friend's Maybe and hearts stay private. A
 *  twin is left out when the copy the lists show is also here or carries the caller's
 *  own decision (db.friend_plan_rows). */
export async function getFriendsPlans() {
  await sleep()
  const me = currentUser()
  const list = currentList()
  const friends = friendEmails(me.email)
  const now = Date.now()
  // showable, as the feed: what the caller marked Not for me stays out until undone
  // (db.NOT_DISLIKED); a friend's own Not for me changes nothing here.
  const rows = allRows()
    .map(view)
    .filter((e) => showable(e, list, now) && friends.some((other) => db.lists[other]?.rsvps?.[e.id] === 'going'))
  const { kept, decided } = twinsOf(listedRows(now), list)
  const here = new Set(rows.map((e) => e.id))
  const events = rows
    .filter((e) => !kept.has(e.id) || !(here.has(kept.get(e.id)) || decided.has(kept.get(e.id))))
    .sort(byStartTime)
    .map((e) => withStatus(toEventCard(e), list))
  return { events }
}

/** PATCH /me */
export async function changeUsername(username) {
  await sleep()
  const user = currentUser() // 401 when signed out
  username = String(username ?? '').trim().toLowerCase()
  if (!/^[a-z0-9_]{3,20}$/.test(username)) {
    throw new ApiError(422, 'Username must be 3 to 20 characters: lowercase letters, digits or underscore.')
  }
  if (RESERVED_USERNAMES.has(username)) throw new ApiError(422, 'That username is reserved')
  // Taken by somebody else; keeping your own is a no-op, as in the backend.
  const owner = Object.entries(db.usernames).find(([, name]) => name === username)
  if (owner && owner[0] !== user.email) throw new ApiError(409, 'That username is taken')
  db.usernames[user.email] = username
  persist()
  return { ...user, username }
}

// `plans` is a route under /friends (GET /friends/plans), so it can never be a username.
const RESERVED_USERNAMES = new Set([
  'admin', 'administrator', 'yardbird', 'support', 'help', 'api', 'root',
  'me', 'you', 'staff', 'moderator', 'mod', 'official', 'system', 'team', 'plans',
])

/** POST /auth/login */
export async function login(email, password) {
  await sleep()
  email = email.toLowerCase()
  checkCredentials(email, password)
  if (!Object.hasOwn(db.users, email) || db.users[email] !== password) {
    throw new ApiError(401, 'Invalid email or password')
  }
  return { token: `mock-token-for-${email}` }
}

/** GET /me: the account, with the friend requests waiting on it (only this route sends that). */
export async function getMe() {
  await sleep()
  const user = currentUser()
  return { ...user, incoming_requests: incomingRequests(user.email) }
}

// -- the profile: stated preferences --------------------------------------------

// contracts/profile.schema.json, read rather than copied, so the limits cannot drift.
const PROFILE_FIELDS = Object.keys(profileSchema.properties)
const PROFILE_LIMITS = Object.fromEntries(PROFILE_FIELDS.map((f) => [f, profileSchema.properties[f].maxItems]))
const SLUG_RULES = {
  topic: profileSchema.$defs.topicSlug,
  source: profileSchema.$defs.sourceId,
}
// The taxonomy kind each topic field holds (main.PROFILE_TOPIC_FIELDS); sources are not checked.
const PROFILE_KINDS = {
  categories: 'category', subcategories: 'subcategory', tags: 'tag',
  less_categories: 'category', less_subcategories: 'subcategory', less_tags: 'tag',
}
const KIND_WORDS = { category: 'category', subcategory: 'subcategory', tag: 'general' }

/** The body of PUT /me/profile as the backend reads it: the retired free-text keys
 *  dropped, then the schema, the taxonomy kinds, and no value in a field and its less_
 *  twin. Every problem listed, `{path, message}` like the backend's jsonschema check, 422. */
function checkProfile(body) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    throw new ApiError(422, [{ path: [], message: 'Profile must be an object' }])
  }
  const profile = Object.fromEntries(Object.entries(body).filter(([key]) => !LEGACY_PROFILE_KEYS.includes(key)))
  const errors = []
  for (const key of Object.keys(profile)) {
    if (!PROFILE_FIELDS.includes(key)) errors.push({ path: [key], message: 'is not a profile field' })
  }
  for (const field of PROFILE_FIELDS) {
    const list = profile[field]
    if (list === undefined) continue
    if (!Array.isArray(list)) {
      errors.push({ path: [field], message: `${JSON.stringify(list)} is not of type 'array'` })
      continue
    }
    if (list.length > PROFILE_LIMITS[field]) errors.push({ path: [field], message: `${JSON.stringify(list)} is too long` })
    if (new Set(list).size !== list.length) errors.push({ path: [field], message: `${JSON.stringify(list)} has non-unique elements` })
    const rule = field.endsWith('sources') ? SLUG_RULES.source : SLUG_RULES.topic
    list.forEach((slug, i) => {
      if (typeof slug !== 'string') errors.push({ path: [field, i], message: `${JSON.stringify(slug)} is not of type 'string'` })
      else if (slug.length > rule.maxLength || !new RegExp(rule.pattern).test(slug)) {
        errors.push({ path: [field, i], message: `'${slug}' does not match '${rule.pattern}'` })
      }
    })
  }
  if (errors.length === 0) {
    for (const [field, kind] of Object.entries(PROFILE_KINDS)) {
      ;(profile[field] ?? []).forEach((slug, i) => {
        if (VOCAB.get(slug)?.kind !== kind) {
          errors.push({ path: [field, i], message: `'${slug}' is not a ${KIND_WORDS[kind]} slug in the taxonomy` })
        }
      })
    }
    for (const field of PROFILE_MORE_FIELDS) {
      const less = `less_${field}`
      ;(profile[less] ?? []).forEach((slug, i) => {
        if ((profile[field] ?? []).includes(slug)) {
          errors.push({ path: [less, i], message: `'${slug}' is in both ${field} and ${less}` })
        }
      })
    }
  }
  if (errors.length) throw new ApiError(422, errors)
  return profile
}

/** GET /me/profile */
export async function getMyProfile() {
  await sleep()
  const { email } = currentUser()
  return structuredClone(db.profiles[email] ?? {})
}

/** PUT /me/profile: replaces the whole profile. The first save, even {}, marks the
 *  account onboarded (GET /me), which is what Skip on the questionnaire sends. Returns
 *  the profile as stored: without the retired free-text keys. */
export async function putMyProfile(body) {
  await sleep()
  const { email } = currentUser()
  const profile = checkProfile(body)
  db.profiles[email] = structuredClone(profile)
  db.onboarded[email] ??= new Date().toISOString()
  persist()
  return structuredClone(profile)
}

const NEW_USER_TEXT = "New to Yardbird: hasn't picked any interests or reacted to any events yet."
const SUMMARY_LIMIT = 900
const DECISION_DAYS = 42

/** A TasteTerm (openapi): the tag, what it is, its words, its signed taste, and where
 *  most of it comes from. `strength` is set once the whole list is known. */
function tasteTerm(tag, taste, origin) {
  return { tag, kind: kindOf(tag), label: labelOf(tag), taste: Math.round(taste * 1e4) / 1e4, strength: 1, origin }
}

/** whyDots' thresholds against the largest |taste|. */
const strengthOf = (taste, max) => {
  const share = max > 0 ? Math.abs(taste) / max : 0
  return share >= 0.67 ? 3 : share >= 0.34 ? 2 : 1
}

/** The user's own learned tastes, without their picks or the crowd (persona's "leans
 *  toward"): only terms resting on enough decisions to speak for them. */
function learnedTastes(rk) {
  const likes = []
  const passes = []
  for (const [tag, [sum, n]] of rk.own) {
    const value = (rk.damp(tag) * sum) / (n + K)
    if (value >= TAU && n >= SURE_LIKE) likes.push([tag, value])
    if (value <= -TAU && n >= SURE_OFTEN) passes.push([tag, value])
  }
  // Ordered by each tag's share in a score (persona._learned), so "evening" sits below the topics.
  const size = ([tag, value]) => Math.abs(value * weightOf(tag))
  likes.sort((a, b) => size(b) - size(a) || (a[0] < b[0] ? -1 : 1))
  passes.sort((a, b) => size(b) - size(a) || (a[0] < b[0] ? -1 : 1))
  return { likes: likes.map(([tag]) => tag), passes: passes.map(([tag]) => tag) }
}

// Taxonomy order (the file's), for listing picks the way persona.py does.
const TAXONOMY_ORDER = new Map([...VOCAB.keys()].map((slug, i) => [slug, i]))
const inTaxonomyOrder = (slugs) => [...slugs].sort((a, b) => (TAXONOMY_ORDER.get(a) ?? 0) - (TAXONOMY_ORDER.get(b) ?? 0))
const and = (items) => (items.length === 1 ? items[0] : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`)

/** The picked categories with their picked subcategories, "Arts & Culture, especially
 *  Film and Music", then subcategories picked without their category, "Lecture (Academic)". */
function interestsOf(profile) {
  const categories = [...new Set(profile.categories ?? [])]
  const subs = [...new Set(profile.subcategories ?? [])]
  const parent = (sub) => VOCAB.get(sub)?.parent
  const out = inTaxonomyOrder(categories).map((c) => {
    const named = inTaxonomyOrder(subs.filter((s) => parent(s) === c)).map(labelOf)
    return labelOf(c) + (named.length ? `, especially ${and(named)}` : '')
  })
  for (const sub of inTaxonomyOrder(subs.filter((s) => !categories.includes(parent(s))))) {
    out.push(parent(sub) ? `${labelOf(sub)} (${labelOf(parent(sub))})` : labelOf(sub))
  }
  return out
}

/** A pick as the kind of event it names, in the reasons' words (persona._pick_words):
 *  "evening events", "events that need registration", "Harvard Innovation Labs events";
 *  PREFERS_WORDS where those read badly as a preference. `source` for a source id. */
function pickWords(value, { source = false } = {}) {
  if (source) return `${sourceLabel(value)} events`
  if (PREFERS_WORDS.has(value)) return PREFERS_WORDS.get(value)
  return attribute(value)
}

// A learned taste that goes against the profile's picks, as a note after it (persona).
const AGAINST_LESS = ' (though they asked for fewer)'
const AGAINST_MORE = ' (though they asked for more)'

/** "Activity: hearted, saved or turned down 16 events in the last 6 weeks; 2 upcoming
 *  events saved." (persona._activity); '' with nothing to count. */
function activityLine({ decisions, saved }) {
  const counts = []
  if (decisions) counts.push(`hearted, saved or turned down ${decisions} ${decisions === 1 ? 'event' : 'events'} in the last 6 weeks`)
  if (saved) counts.push(`${saved} upcoming ${saved === 1 ? 'event' : 'events'} saved`)
  return counts.length ? `Activity: ${counts.join('; ')}.` : ''
}

/** The written profile (persona.describe): labelled lines within 900 characters, each
 *  line given what the ones before left, from the stated picks, the learned tastes,
 *  friends and activity; never the titles of the user's saves. */
function personaText(rk, activity, friendsWithPlans) {
  const picks = (field) => [...new Set(rk.profile[field] ?? [])]
  const learned = learnedTastes(rk)
  const lines = []
  let budget = SUMMARY_LIMIT
  const push = (line) => {
    lines.push(line)
    budget -= line.length + 1
  }
  const listing = (items, limit, sep) => {
    let out = ''
    for (const item of items) {
      const longer = out ? `${out}${sep}${item}` : item
      if (longer.length > limit) break
      out = longer
    }
    return out
  }
  const who = picks('tags').filter((t) => WHO_TAGS.has(t)).map((t) => WHO_WORDS.get(t))
  const more = new Set(profileBag(rk.profile, PROFILE_MORE_FIELDS))
  const less = new Set(profileBag(rk.profile, PROFILE_LESS_FIELDS))
  const preferences = [
    ['Who', who.length ? [and(who)] : [], '; '],
    ['Interested in', interestsOf(rk.profile), '; '],
    ['Prefers', picks('tags').filter((t) => !WHO_TAGS.has(t)).map((t) => pickWords(t)), ', '],
    ['Organizers they like', picks('sources').map(sourceLabel), ', '],
    ['Wants less of', [...new Set([
      ...picks('less_categories'), ...picks('less_subcategories'), ...picks('less_tags'),
    ].map((t) => pickWords(t)).concat(picks('less_sources').map((id) => pickWords(id, { source: true }))))], ', '],
    ['From their activity, leans toward', learned.likes.slice(0, 6).map((t) => attribute(t) + (less.has(t) ? AGAINST_LESS : '')), ', '],
    ['Usually passes on', learned.passes.slice(0, 4).map((t) => attribute(t) + (more.has(t) ? AGAINST_MORE : '')), ', '],
  ]
  for (const [heading, items, sep] of preferences) {
    const text = items.length ? listing(items, budget - heading.length - 3, sep) : ''
    if (text) push(`${heading}: ${text}.`)
  }
  if (lines.length === 0) push(NEW_USER_TEXT)
  if (friendsWithPlans) {
    const line = `Friends: ${friendsWithPlans} ${friendsWithPlans === 1 ? 'friend has' : 'friends have'} upcoming plans.`
    if (line.length <= budget) push(line)
  }
  const line = activityLine(activity)
  if (line && line.length <= budget) push(line)
  return lines.join('\n')
}

/** GET /me/taste: how Yardbird sees the user (TasteProfile). */
export async function getMyTaste() {
  await sleep()
  const user = currentUser()
  const list = currentList()
  const rk = rankingFor(user.email)
  const terms = [...new Set([...rk.own.keys(), ...rk.stated.keys()])].map((tag) => {
    const p = rk.taste(tag)
    const shares = [['stated', Math.abs(p.stated)], ['revealed', Math.abs(p.own)], ['crowd', Math.abs(p.crowd)]]
    const origin = shares.reduce((best, next) => (next[1] > best[1] ? next : best))[0]
    return tasteTerm(tag, p.value * weightOf(tag), origin) // at the size a score counts it
  }).filter((t) => Math.abs(t.taste) >= TAU)
  const likes = terms.filter((t) => t.taste > 0).sort((a, b) => b.taste - a.taste || (a.tag < b.tag ? -1 : 1)).slice(0, 8)
  const passes = terms.filter((t) => t.taste < 0).sort((a, b) => a.taste - b.taste || (a.tag < b.tag ? -1 : 1)).slice(0, 5)
  // What students here save most: the crowd's strongest tastes past the noise cut, with
  // dots against the strongest of them (the user's own are against likes and passes).
  const crowd = [...rk.crowdSums.keys()]
    .map((tag) => tasteTerm(tag, rk.crowdTaste(tag) * weightOf(tag), 'crowd'))
    .filter((t) => t.taste >= TAU)
    .sort((a, b) => b.taste - a.taste || (a.tag < b.tag ? -1 : 1))
    .slice(0, 5)
  const own = [...likes, ...passes]
  for (const [group, max] of [[own, Math.max(0, ...own.map((t) => Math.abs(t.taste)))], [crowd, crowd[0]?.taste ?? 0]]) {
    for (const term of group) term.strength = strengthOf(term.taste, max)
  }

  const since = rk.now - DECISION_DAYS * DAY_MS
  const decisions = [...outcomes(list).keys()].filter((id) => !list.at[id] || Date.parse(list.at[id]) >= since).length
  const saved = Object.keys(list.rsvps).filter((id) => {
    const e = rk.byId.get(Number(id))
    return e && !e.hidden && isUpcoming(e, rk.now)
  }).length
  const friendsWithPlans = friendEmails(user.email).filter((other) =>
    Object.entries(db.lists[other]?.rsvps ?? {}).some(([id, status]) => {
      const e = rk.byId.get(Number(id))
      return status === 'going' && e && !e.hidden && e.duplicate_of === null && isUpcoming(e, rk.now)
    })).length
  const activity = { decisions, saved }
  return {
    summary: personaText(rk, activity, friendsWithPlans),
    personalized: rk.personalized,
    likes,
    passes,
    crowd,
    stated: structuredClone(rk.profile),
    activity,
    as_of: nyIso(rk.now),
  }
}

// -- feed, plans, decisions -----------------------------------------------------

const FEED_SORTS = ['recommended', 'soonest']

/** GET /feed's query, validated as FastAPI would: 422 with {loc, msg}, or "Malformed cursor". */
function feedQuery(params) {
  const p = params ?? {}
  const errors = []
  const sort = p.sort ?? 'recommended'
  if (!FEED_SORTS.includes(sort)) errors.push({ loc: ['query', 'sort'], msg: "Input should be 'recommended' or 'soonest'" })
  const limit = p.limit === undefined || p.limit === null ? 20 : Number(p.limit)
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) {
    errors.push({ loc: ['query', 'limit'], msg: 'Input should be an integer from 1 to 100' })
  }
  if (errors.length) throw new ApiError(422, errors)
  let after = null
  if (p.cursor !== undefined && p.cursor !== null) {
    after = decodeCursor(p.cursor)
    if (!after) throw new ApiError(422, 'Malformed cursor')
  }
  const listOf = (v) => (v === undefined || v === null ? [] : (Array.isArray(v) ? v : [v]).map(String))
  return { sort, limit, after, categories: listOf(p.category), subcategories: listOf(p.subcategory), tags: listOf(p.tag) }
}

// The cursor is opaque to clients (app/cursor.py): the last row's start and id.
const encodeCursor = (e) => btoa(JSON.stringify([e.start_time, e.id]))
function decodeCursor(text) {
  try {
    const [start, id] = JSON.parse(atob(String(text)))
    if (typeof start === 'string' && !Number.isNaN(Date.parse(start)) && Number.isInteger(id)) {
      return { start: Date.parse(start), id }
    }
  } catch {
    // Not one of ours.
  }
  return null
}
const isAfter = (e, after) => {
  const start = Date.parse(e.start_time)
  return start > after.start || (start === after.start && e.id > after.id)
}

/** The tag filters of GET /feed: OR within a kind, AND across; unknown slugs match nothing. */
const matchesFilters = (e, q) => {
  const any = (have, want) => want.length === 0 || want.some((slug) => have.includes(slug))
  return any(e.categories, q.categories) && any(e.subcategories, q.subcategories) && any(e.general_tags, q.tags)
}

// -- the recap: GET /me/recap ------------------------------------------------------
//
// The mock has no past: every fixture event is moved forward to be upcoming. So a recap
// tells a sample history instead: fixture events with a place, moved into the period
// asked for (each keeps its time of day; its days spread over the month, the same ones
// for a month every time), as if the user had gone to them, with maya at every third.
// Every number is then worked out from those events the way backend/app/recap.py does,
// in New York time, so each slide and card of the recap has something real to draw.
// The picks are the top of the user's own feed, so they open in the event panel.

const RECAP_FIRST_YEAR = 2020 // recap.FIRST_YEAR
const RECAP_PICKER_MONTHS = 6
const RECAP_BAD_PERIOD = 'period must be a month (YYYY-MM) or a year (YYYY)'
const RECAP_YARD = [42.3744, -71.1169]
const RECAP_ALLSTON = [42.365, -71.1235]
const RECAP_RIVER_LAT = 42.37
const RECAP_BEYOND_KM = 2.5
const RECAP_WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
// recap.BIRDS: [emoji, name, line]
const RECAP_BIRDS = {
  egg: ['🥚', 'Still in the nest', 'Go to one event and your bird hatches.'],
  hatchling: ['🐣', 'The Hatchling', 'Just getting your wings.'],
  career: ['🦅', 'The Eagle', 'Eyes on the horizon: fairs, talks and people who open doors.'],
  academic: ['🦉', 'The Owl', 'Here for the big ideas: lectures, seminars and late questions.'],
  arts: ['🦚', 'The Peacock', 'Drawn to color, stage and screen.'],
  social: ['🦜', 'The Parrot', 'Never misses a good gathering.'],
  community: ['🕊️', 'The Dove', 'Shows up for the community.'],
  wellness: ['🦩', 'The Flamingo', 'Balance is everything.'],
  flock: ['🪿', 'The Goose', 'Flies in formation: friends make every event better.'],
  yardbird: ['🐦', 'The Yardbird', 'A little of everything, and no single favorite.'],
}
const RECAP_CATEGORY_WORDS = {
  career: 'career events', academic: 'academic talks and seminars', arts: 'arts and culture',
  social: 'social events', community: 'community and civic events', wellness: 'wellness and recreation',
}
// recap.BADGES: key, emoji, name, what earns it, month goal, year goal, stat, [one, many]
const RECAP_BADGES = [
  ['first-flight', '🪶', 'First flight', 'Go to an event', 1, 1, 'went', ['event', 'events']],
  ['regular', '📅', 'Regular', 'Go to {goal} events', 4, 24, 'went', ['event', 'events']],
  ['night-owl', '🌙', 'Night owl', 'Go to {goal} events that start after 5 PM', 3, 12, 'evening', ['evening event', 'evening events']],
  ['early-bird', '🌅', 'Early bird', 'Go to {goal} events that start before 11 AM', 2, 8, 'early', ['morning event', 'morning events']],
  ['explorer', '🧭', 'Explorer', 'Go to events from {goal} different schools', 4, 6, 'schools', ['school', 'schools']],
  ['well-rounded', '🎨', 'Well-rounded', 'Go to {goal} kinds of events', 4, 5, 'categories', ['kind of event', 'kinds of events']],
  ['free-food', '🍕', 'Free food finder', 'Go to {goal} events with food', 3, 10, 'food', ['event with food', 'events with food']],
  ['flock', '🪿', 'Flock together', 'Go to {goal} events a friend is going to', 2, 8, 'with_friends', ['event with friends', 'events with friends']],
  ['on-a-roll', '🔥', 'On a roll', 'Go out {goal} weeks in a row', 3, 8, 'week_streak', ['week in a row', 'weeks in a row']],
  ['both-banks', '🌉', 'Both banks', 'Go to events in Cambridge and in Allston', 2, 2, 'banks', ['bank of the Charles', 'banks of the Charles']],
  ['trailblazer', '✨', 'Trailblazer', "Go to a kind of event you've never been to", 1, 3, 'first_time', ['new kind of event', 'new kinds of events']],
  ['marathon', '⏱️', 'Marathon', 'Spend {goal} hours at events', 15, 60, 'hours', ['hour', 'hours']],
]

const recapSeed = (text) => [...text].reduce((h, ch) => (Math.imul(h, 31) + ch.charCodeAt(0)) >>> 0, 7)
const recapPlural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** The period a request names, like recap.parse_period: last month by default. */
function recapPeriod(text, now) {
  const c = nyClock(now)
  let kind = 'month'
  let y = c.month === 1 ? c.year - 1 : c.year
  let m = c.month === 1 ? 12 : c.month - 1
  if (text) {
    if (/^\d{4}-\d{2}$/.test(text)) {
      ;[y, m] = text.split('-').map(Number)
      if (m < 1 || m > 12) throw new ApiError(422, RECAP_BAD_PERIOD)
    } else if (/^\d{4}$/.test(text)) {
      kind = 'year'
      y = Number(text)
    } else throw new ApiError(422, RECAP_BAD_PERIOD)
  }
  if (y < RECAP_FIRST_YEAR) throw new ApiError(422, `Yardbird has no recaps before ${RECAP_FIRST_YEAR}`)
  return recapPeriodOf(kind, y, m, now)
}

function recapPeriodOf(kind, y, m, now) {
  const start = kind === 'month' ? nyInstant(y, m, 1) : nyInstant(y, 1, 1)
  const end = kind === 'month' ? nyInstant(y, m + 1, 1) : nyInstant(y + 1, 1, 1)
  if (start > now) throw new ApiError(422, "That period hasn't started yet")
  const name = kind === 'month' ? MONTH_NAMES[m - 1] : String(y)
  return {
    key: kind === 'month' ? `${y}-${pad(m)}` : String(y), kind, y, m, start, end, name,
    label: kind === 'month' ? `${name} ${y}` : name, complete: end <= now,
  }
}

/** The sample month: 6 to 12 fixture events with a place, moved into it, up to now. */
function recapMonthRows(y, m, now) {
  const mapped = allRows().map(view).filter((e) => e.location_lat != null && !e.hidden)
  const seed = recapSeed(`${y}-${m}`)
  const count = 6 + (seed % 7)
  const length = new Date(Date.UTC(y, m, 0)).getUTCDate()
  const rows = []
  for (let i = 0; i < count; i += 1) {
    const e = mapped[(seed + i * 7) % mapped.length]
    const at = nyClock(Date.parse(e.start_time))
    const start = nyInstant(y, m, 1 + Math.floor(((i + 0.3) / count) * length), at.hour, at.minute)
    if (start > now) break
    const span = e.end_time ? Date.parse(e.end_time) - Date.parse(e.start_time) : 0
    rows.push({ ...e, start, span, friends: i % 3 === 1 ? ['maya'] : [] })
  }
  return rows
}

function recapRows(period, now) {
  const months = period.kind === 'month' ? [period.m] : Array.from({ length: 12 }, (_, i) => i + 1)
  return months.flatMap((m) => recapMonthRows(period.y, m, now))
}

function recapKm([lat1, lng1], [lat2, lng2]) {
  const rad = Math.PI / 180
  const h = Math.sin(((lat2 - lat1) * rad) / 2) ** 2
    + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lng2 - lng1) * rad) / 2) ** 2
  return 2 * 6371.0088 * Math.asin(Math.sqrt(h))
}

function recapBank(point) {
  if (recapKm(point, RECAP_YARD) > RECAP_BEYOND_KM) return null
  return point[0] < RECAP_RIVER_LAT && recapKm(point, RECAP_ALLSTON) < recapKm(point, RECAP_YARD) ? 'allston' : 'cambridge'
}

function recapRun(sorted, step) {
  let best = 0
  let run = 0
  let previous = null
  for (const value of sorted) {
    run = previous !== null && value - previous === step ? run + 1 : 1
    best = Math.max(best, run)
    previous = value
  }
  return best
}

function recapPersona(n, categories, withFriends, period) {
  const bird = (key, why) => {
    const [emoji, name, line] = RECAP_BIRDS[key]
    return { key, emoji, name, line, why }
  }
  if (n === 0) return bird('egg', `No events ${period.complete ? 'in' : 'yet in'} ${period.name}.`)
  if (n < 3) return bird('hatchling', `${recapPlural(n, 'event')} in ${period.name}. ${3 - n} more and your bird takes shape.`)
  const top = categories.find((c) => c.slug in RECAP_CATEGORY_WORDS)
  const categoryStrength = top ? top.count / n / 0.4 : 0
  const flockStrength = withFriends >= 3 ? withFriends / n / 0.5 : 0
  if (flockStrength >= 1 && flockStrength > categoryStrength) return bird('flock', `${withFriends} of your ${n} events were with friends.`)
  if (categoryStrength >= 1) return bird(top.slug, `${top.count} of your ${n} events were ${RECAP_CATEGORY_WORDS[top.slug]}.`)
  if (categories.length === 1) return bird('yardbird', `${n} events, and not one of them fits in a box.`)
  return bird('yardbird', `${categories.length} kinds of events, and none more than ${Math.round((100 * categories[0].count) / n)}% of them.`)
}

function recapBadges(stats, period) {
  const out = RECAP_BADGES.map(([key, emoji, name, description, monthGoal, yearGoal, stat, [one, many]], order) => {
    const goal = period.kind === 'month' ? monthGoal : yearGoal
    const progress = Math.min(stats[stat], goal)
    const earned = stats[stat] >= goal
    const left = Math.round((goal - progress) * 10) / 10
    let hint = null
    if (!earned) hint = key === 'both-banks' ? (progress ? 'One event across the river' : 'Events on both sides of the river') : `${left} more ${left === 1 ? one : many}`
    return { key, emoji, name, description: description.replace('{goal}', goal), goal, progress: Math.round(progress * 10) / 10, earned, hint, order }
  })
  out.sort((a, b) => (a.earned === b.earned ? 0 : a.earned ? -1 : 1) || b.progress / b.goal - a.progress / a.goal || a.order - b.order)
  return out.map(({ order: _order, ...badge }) => badge)
}

/** GET /me/recap (Recap). */
export async function getRecap(period) {
  await sleep()
  currentUser()
  const list = currentList()
  const now = Date.now()
  const p = recapPeriod(period, now)
  const rows = recapRows(p, now)
  const n = rows.length
  const previous = p.kind === 'month' ? recapPeriodOf('month', p.m === 1 ? p.y - 1 : p.y, p.m === 1 ? 12 : p.m - 1, now) : recapPeriodOf('year', p.y - 1, 1, now)

  // Where: places by coordinates, the path between them, the banks.
  const spots = new Map()
  rows.forEach((r, order) => {
    const key = `${r.location_lat.toFixed(4)},${r.location_lng.toFixed(4)}`
    const spot = spots.get(key) ?? { name: r.location_name || 'A place on campus', lat: r.location_lat, lng: r.location_lng, count: 0, first: order }
    spot.count += 1
    spots.set(key, spot)
  })
  const places = [...spots.values()].sort((a, b) => b.count - a.count || a.first - b.first).map(({ first: _first, ...spot }) => spot)
  const points = rows.map((r) => [r.location_lat, r.location_lng])
  const km = points.slice(1).reduce((sum, point, i) => sum + recapKm(points[i], point), 0)
  const banks = [...new Set(points.map(recapBank).filter(Boolean))].sort()
  const farthest = rows.reduce((best, r) => (!best || recapKm([r.location_lat, r.location_lng], RECAP_YARD) > recapKm([best.location_lat, best.location_lng], RECAP_YARD) ? r : best), null)
  const farthestKm = farthest ? recapKm([farthest.location_lat, farthest.location_lng], RECAP_YARD) : 0

  // What: categories (the primary one, as the tiles show it), subcategories, keywords, hosts.
  const count = (values) => values.reduce((map, v) => map.set(v, (map.get(v) ?? 0) + 1), new Map())
  const byCount = (map) => [...map.entries()].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))
  const categories = byCount(count(rows.map((r) => r.categories[0] ?? 'other'))).map(([slug, c]) => ({
    slug, label: labelOf(slug), count: c, share: Math.round((c / n) * 1000) / 1000, first_time: false,
  }))
  const subcategories = byCount(count(rows.flatMap((r) => r.subcategories))).slice(0, 5).map(([slug, c]) => ({ slug, label: labelOf(slug), count: c }))
  const keywords = byCount(count(rows.flatMap((r) => r.keywords))).slice(0, 10).map(([slug, c]) => ({ slug, label: slug.replaceAll('-', ' '), count: c }))
  const sources = byCount(count(rows.map((r) => r.source_id))).map(([id, c]) => ({ source_id: id, label: sourceLabel(id), count: c, aggregator: AGGREGATOR_SOURCES.has(id) }))

  // When: the clock, the week, the days.
  const hours = Array(24).fill(0)
  const weekdays = Array(7).fill(0)
  const grid = RECAP_WEEKDAYS.map(() => [0, 0, 0])
  const parts = { morning: 0, afternoon: 0, evening: 0 }
  let early = 0
  const days = new Map()
  for (const r of rows) {
    const c = nyClock(r.start)
    const weekday = (c.weekday + 6) % 7 // Monday first, like Python's weekday()
    weekdays[weekday] += 1
    days.set(nyDay(r.start), (days.get(nyDay(r.start)) ?? 0) + 1)
    if (c.hour === 0 && c.minute === 0) continue
    const part = c.hour < 12 ? 'morning' : c.hour < EVENING_HOUR ? 'afternoon' : 'evening'
    hours[c.hour] += 1
    parts[part] += 1
    grid[weekday][['morning', 'afternoon', 'evening'].indexOf(part)] += 1
    if (c.hour < 11) early += 1
  }
  const timed = parts.morning + parts.afternoon + parts.evening
  const share = (part) => (timed ? parts[part] / timed : 0)
  const [rhythmKey, label, line] = !timed ? [null, null, null]
    : share('evening') >= 0.5 ? ['evening', 'Evening person', 'Most of your events started after 5 PM.']
      : share('morning') >= 0.4 ? ['morning', 'Morning person', 'A lot of your events started before noon.']
        : share('afternoon') >= 0.5 ? ['afternoon', 'Afternoon regular', 'Afternoons were your time.']
          : ['anytime', 'Around the clock', 'Morning, afternoon or evening: you went whenever.']
  const busiest = weekdays.indexOf(Math.max(...weekdays))
  const dayList = [...days.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([date, c]) => ({ date, count: c }))
  const dayNumbers = dayList.map((d) => Date.parse(`${d.date}T00:00:00Z`) / DAY_MS)
  const weekStarts = new Map()
  for (const d of dayList) {
    const at = Date.parse(`${d.date}T00:00:00Z`)
    const monday = at - ((new Date(at).getUTCDay() + 6) % 7) * DAY_MS
    weekStarts.set(monday, (weekStarts.get(monday) ?? 0) + d.count)
  }
  const busiestWeek = [...weekStarts.entries()].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0]
  const weekStreak = recapRun([...weekStarts.keys()].sort((a, b) => a - b).map((ms) => Math.round(ms / WEEK_MS)), 1)

  // Who: maya, at every third.
  const withFriends = rows.filter((r) => r.friends.length).length
  const hoursAt = rows.reduce((sum, r) => sum + (r.span > 0 && r.span <= 6 * HOUR_MS ? r.span / HOUR_MS : 1.5), 0)
  const schools = sources.filter((s) => !s.aggregator).length
  const stats = {
    went: n, evening: parts.evening, early, schools, categories: categories.length,
    food: rows.filter((r) => r.general_tags.includes('food-provided')).length, with_friends: withFriends,
    week_streak: weekStreak, banks: banks.length, first_time: 0, hours: hoursAt,
  }

  // Next: this user's plans and the top of their feed.
  const feed = (await getFeed()).events
  const planned = Object.entries(list.rsvps).filter(([id, s]) => s === 'going' && feed.some((e) => e.id === Number(id))).length
  const picks = feed.filter((e) => e.rsvp_status === 'none' && !e.liked && Date.parse(e.start_time) > now).slice(0, 3)

  // The picker: this month and the five before it, then the years they touch.
  const months = []
  const today = nyClock(now)
  for (let i = 0; i < RECAP_PICKER_MONTHS; i += 1) {
    const at = new Date(Date.UTC(today.year, today.month - 1 - i, 1))
    const option = recapPeriodOf('month', at.getUTCFullYear(), at.getUTCMonth() + 1, now)
    months.push({ key: option.key, kind: 'month', label: option.label, complete: option.complete, went: recapMonthRows(option.y, option.m, now).length })
  }
  const years = [...new Set(months.map((m) => Number(m.key.slice(0, 4))))].map((y) => {
    const option = recapPeriodOf('year', y, 1, now)
    return { key: option.key, kind: 'year', label: option.label, complete: option.complete, went: months.filter((m) => m.key.startsWith(option.key)).reduce((sum, m) => sum + m.went, 0) }
  })

  return {
    period: { key: p.key, kind: p.kind, name: p.name, label: p.label, start: nyIso(p.start), end: nyIso(p.end), complete: p.complete },
    previous: { key: previous.key, label: previous.label, name: previous.name, went: recapRows(previous, now).length },
    periods: [...months, ...years],
    totals: {
      went: n, planned: 0, hours: Math.round(hoursAt * 2) / 2, places: places.length, schools, categories: categories.length,
      km: Math.round(km * 10) / 10, eyed: Math.min(3, n), hearts: n + 4, turned_down: Math.round(n / 3), seen: n * 9,
      with_friends: withFriends, food: stats.food, evening: parts.evening,
    },
    // A sample campus of 40, where more events rank higher.
    rank: n ? { percentile: Math.min(97, 60 + n * 3), population: 40 } : null,
    events: rows.map((r, i) => ({
      id: 100000 + i,
      title: r.title,
      start_time: nyIso(r.start),
      end_time: r.span > 0 ? nyIso(r.start + r.span) : null,
      timed: true,
      location_name: r.location_name,
      location_lat: r.location_lat,
      location_lng: r.location_lng,
      bank: recapBank([r.location_lat, r.location_lng]),
      category: r.categories[0] ?? 'other',
      category_label: labelOf(r.categories[0] ?? 'other'),
      source_id: r.source_id,
      source_label: sourceLabel(r.source_id),
      source_url: r.source_url ?? null,
      image_url: r.image_url ?? null,
      friends: r.friends,
    })),
    places: places.slice(0, 8),
    home_base: places[0]?.count >= 2 ? places[0] : null,
    farthest: farthest && farthestKm >= 0.5 ? { title: farthest.title, location_name: farthest.location_name, km: Math.round(farthestKm * 10) / 10 } : null,
    banks,
    categories,
    subcategories,
    keywords,
    sources,
    rhythm: {
      hours, weekdays, grid, timed, dayparts: parts, key: rhythmKey, label, line,
      busiest_weekday: weekdays[busiest] ? RECAP_WEEKDAYS[busiest] : null,
    },
    calendar: {
      days: dayList,
      active_days: dayList.length,
      day_streak: recapRun(dayNumbers, 1),
      week_streak: weekStreak,
      busiest_week: busiestWeek ? { start: new Date(busiestWeek[0]).toISOString().slice(0, 10), count: busiestWeek[1] } : null,
    },
    friends: withFriends ? [{ username: 'maya', count: withFriends }] : [],
    persona: recapPersona(n, categories, withFriends, p),
    badges: recapBadges(stats, p),
    next: { planned, goal: n + 1, picks },
  }
}

/**
 * GET /feed. `recommended` (the default) is the mock's Pecking Order: one response, each
 * card with `score`, `match` and `reasons`. The match tiers are cut over the user's whole
 * upcoming feed, so a card's tier does not change with the tag filters. `soonest` is
 * plain start order and pages by keyset.
 */
export async function getFeed(params) {
  await sleep()
  const user = currentUser()
  const list = currentList()
  const query = feedQuery(params)
  const rk = rankingFor(user.email)
  // What the backend's VISIBLE clause drops: hidden events and duplicates (the feed shows
  // the original); then what is over, what this user turned down, and the other copy of
  // an event listed twice (twins, found among what the filters allow).
  const base = feedRows(rk, list)
  const rows = feedRows(rk, list, (e) => matchesFilters(e, query))
  if (query.sort === 'soonest') {
    const ordered = rows.sort(byStartTime).filter((e) => !query.after || isAfter(e, query.after))
    const page = ordered.slice(0, query.limit)
    return {
      events: page.map((e) => withStatus(toEventCard(e), list)),
      next_cursor: ordered.length > query.limit ? encodeCursor(page.at(-1)) : null,
      personalized: rk.personalized,
    }
  }
  const tier = rk.personalized ? matchTiers(scoreRows(rk, base, list)) : () => null
  const ordered = rankedOrder(rk, scoreRows(rk, rows, list))
  return {
    events: ordered.map((s) => scoredCard(s, list, { score: s.score, match: tier(s) })),
    next_cursor: null,
    personalized: rk.personalized,
  }
}

/** GET /me/rsvps: upcoming Going and Maybe events. An event an admin later marks a
 *  duplicate stays (the user chose that row); a hidden one does not. One copy of an
 *  event listed twice (twins). */
export async function getMyList() {
  await sleep()
  const list = currentList()
  const now = Date.now()
  const { kept } = twinsOf(listedRows(now), list)
  return allRows()
    .filter((row) => list.rsvps[row.id] && !isHidden(row.id) && !kept.has(row.id))
    .map(view)
    .filter((e) => isUpcoming(e, now))
    .sort(byStartTime)
    .map((e) => withStatus(toEventCard(e), list))
}

/** GET /me/plans: upcoming events the user is going to, said Maybe to, or hearted,
 *  soonest first, with GET /me/rsvps's visibility: one copy of an event listed twice. */
export async function getMyPlans() {
  await sleep()
  const list = currentList()
  const now = Date.now()
  const { kept } = twinsOf(listedRows(now), list)
  const events = allRows()
    .filter((row) => isSaved(row.id, list) && !isHidden(row.id) && !kept.has(row.id))
    .map(view)
    .filter((e) => isUpcoming(e, now))
    .sort(byStartTime)
    .map((e) => withStatus(toEventCard(e), list))
  return { events }
}

/** When a pair's decision last changed, for /me/taste's activity count; gone with the decision. */
function stamp(list, id) {
  if (list.rsvps[id] || list.liked[id] || list.hidden.includes(id)) list.at[id] = new Date().toISOString()
  else delete list.at[id]
}

/** POST /events/{id}/rsvp with body {status: "going" | "interested"} */
export async function setRsvp(id, status = 'going') {
  await sleep()
  const list = currentList()
  rowOr404(id)
  if (status !== 'going' && status !== 'interested') throw new ApiError(422, 'status must be going or interested.')
  list.rsvps[id] = status // one entry per user and event: saving again overwrites it
  stamp(list, Number(id))
  persist()
  return null
}

/** DELETE /events/{id}/rsvp */
export async function deleteRsvp(id) {
  await sleep()
  const list = currentList()
  rowOr404(id)
  delete list.rsvps[id] // succeeds whether or not there was one
  stamp(list, Number(id))
  persist()
  return null
}

/** POST /events/{id}/interaction with body {action: "like" | "dislike" | "skip"} */
export async function recordInteraction(id, action) {
  await sleep()
  const list = currentList()
  rowOr404(id)
  // The real backend appends a row to `interactions` for the recommender. The mock keeps
  // only what is visible, which follows the latest signal: `liked` while it is a like,
  // hidden while it is a dislike (a later like or skip, Undo, brings the event back).
  // Both are counted per user for the admin's stats.
  if (action === 'like') list.liked[id] = true
  else delete list.liked[id]
  list.hidden = list.hidden.filter((h) => h !== Number(id))
  if (action === 'dislike') list.hidden.push(Number(id))
  stamp(list, Number(id))
  persist()
  return null
}

/** POST /signals with body {signals: [...]}. The real backend aggregates these into the
 *  recommender's totals; the mock just keeps the raw rows (capped) so the pipeline can
 *  be inspected in localStorage and asserted in tests. Never throws: best-effort. */
export async function postSignals(signals) {
  const email = getToken() && getEmail()
  if (!email || !Array.isArray(signals)) return null
  const at = new Date().toISOString()
  db.signals.push(...signals.map((s) => ({ ...s, email, at })))
  db.signals = db.signals.slice(-500)
  persist()
  return null
}

// -- the assistant: Chat ---------------------------------------------------------
//
// app/assistant.py's pipeline with code where the model would be. plan: a keyword
// planner turns the question into an AskPlan, validated like the model's would be.
// gather: the user's upcoming events filtered by the plan (relaxed in the backend's
// order when fewer than three fit), then two channels of at most ten, taste (the mock
// ranking, undecided first) and question (a word match standing in for retrieval).
// compose: a deterministic pick among the candidates, "Mock answer:" words, and the
// rest of both channels in `more`.

const ASK_LIMIT = 20 // questions per user per ASK_WINDOW_MS, then 429
const ASK_WINDOW_MS = 10 * 60 * 1000
const QUESTION_LIMIT = 500
const TURN_LIMIT = 600
const HISTORY_LIMIT = 6
const SHOWN_LIMIT = 6
const PLAN_INTENTS = ['find_events', 'about_shown_events', 'off_topic', 'smalltalk']
const PLAN_WHEN = ['any', 'today', 'tomorrow', 'this_weekend', 'next_7_days', 'next_week', 'this_month', 'specific_dates']
const PLAN_TIMES = ['any', 'morning', 'afternoon', 'evening']
const PLAN_WANT = 4
const WINDOW_DAYS = 60 // the farthest a search reaches
const WIDENED_DAYS = 14 // what relaxing the window widens it to
const CHANNEL_LIMIT = 10
const CANDIDATE_LIMIT = 20
const NO_MODEL_PICKS = 4
// The backend's code-written words (app/assistant.py), word for word.
const SUGGESTIONS = ["What's on this weekend?", 'Free food today', 'AI or data science talks this week']
const OFF_TOPIC_ANSWER = "I can only help you find and choose events on Yardbird. Ask me what's happening on campus."
const NO_FRIENDS = "You haven't added any friends on Yardbird yet. Find them in Social, then ask me again."
const MAX_FRIEND_NAMES = 5
const MAX_NAMED = 3 // more titles than this in one message name none of them (assistant.MAX_NAMED)
const WHY_NAMED = 'The event you asked about'
const WHY_SOON = 'Coming up soon'
const GREETING = "Hi! I'm Yardbird's events assistant: ask me what's on by topic, day or school."
const GREETING_WITH_PICKS = `${GREETING} Here are a few picks to start.`

// The per-user sliding window lives in memory, like the backend's per-process one.
const askTimes = new Map()

function throttleAsk(email, now) {
  const recent = (askTimes.get(email) ?? []).filter((t) => now - t < ASK_WINDOW_MS)
  if (recent.length >= ASK_LIMIT) {
    askTimes.set(email, recent)
    throw new ApiError(429, "You're asking quickly. Try again in a minute.")
  }
  recent.push(now)
  askTimes.set(email, recent)
}

/** AskRequest, validated as pydantic would: 422 with {loc, msg} for each problem. The
 *  previous plan is never a reason for a 422 (normalizePlan coerces it). */
function checkAskRequest(body) {
  const errors = []
  const bad = (loc, msg) => errors.push({ loc: ['body', ...loc], msg })
  const question = typeof body.question === 'string' ? body.question.trim() : null
  if (body.question === undefined) bad(['question'], 'Field required')
  else if (question === null) bad(['question'], 'Input should be a valid string')
  else if (question.length === 0) bad(['question'], 'String should have at least 1 character')
  else if (question.length > QUESTION_LIMIT) bad(['question'], `String should have at most ${QUESTION_LIMIT} characters`)
  // A turn as main.AskTurn reads it: a role, text up to 600 characters (missing is ""),
  // at most six integer event ids, and any other key ignored.
  const history = body.history ?? []
  const turns = []
  if (!Array.isArray(history)) bad(['history'], 'Input should be a valid list')
  else {
    if (history.length > HISTORY_LIMIT) bad(['history'], `List should have at most ${HISTORY_LIMIT} items`)
    history.forEach((turn, i) => {
      if (!turn || typeof turn !== 'object' || Array.isArray(turn)) {
        bad(['history', i], 'Input should be a valid dictionary')
        return
      }
      const { role, text = '', event_ids: shown = [] } = turn
      if (role !== 'user' && role !== 'assistant') bad(['history', i, 'role'], "Input should be 'user' or 'assistant'")
      if (typeof text !== 'string') bad(['history', i, 'text'], 'Input should be a valid string')
      else if (text.length > TURN_LIMIT) bad(['history', i, 'text'], `String should have at most ${TURN_LIMIT} characters`)
      if (!Array.isArray(shown) || shown.length > SHOWN_LIMIT || !shown.every((id) => Number.isInteger(id))) {
        bad(['history', i, 'event_ids'], `Input should be a list of at most ${SHOWN_LIMIT} integers`)
      }
      turns.push({ role, text, event_ids: shown })
    })
  }
  if (body.replan !== undefined && typeof body.replan !== 'boolean') bad(['replan'], 'Input should be a valid boolean')
  if (errors.length) throw new ApiError(422, errors)
  const previous = body.previous_plan
  return {
    question,
    history: turns,
    previousPlan: previous && typeof previous === 'object' && !Array.isArray(previous) ? previous : null,
    replan: body.replan !== false,
  }
}

/** Plain text: no control characters, no URLs, no Markdown marks, one space between words. */
const plainText = (text) =>
  String(text ?? '')
    // eslint-disable-next-line no-control-regex -- strips control characters on purpose
    .replace(/[\u0000-\u001f\u007f]/g, ' ')
    .replace(/https?:\/\/\S+|www\.\S+/gi, '')
    .replace(/[*_`#>[\]]/g, '')
    .replace(/\s+/g, ' ')
    .trim()

/** A plan, from the model or sent back by the client, made valid: unknown slugs dropped,
 *  lists cut, want clamped, dates checked, and every bad value coerced, never refused. */
function normalizePlan(raw) {
  const p = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {}
  const oneOf = (value, allowed, fallback) => (allowed.includes(value) ? value : fallback)
  const slugs = (value, ok, max) =>
    [...new Set((Array.isArray(value) ? value : []).filter((s) => typeof s === 'string' && ok(s)))].slice(0, max)
  let when = oneOf(p.when, PLAN_WHEN, 'any')
  let from = dayStart(p.date_from) === null ? null : p.date_from
  let to = dayStart(p.date_to) === null ? null : p.date_to
  if (when === 'specific_dates') {
    from ??= to
    to ??= from
    if (!from) when = 'any'
    else if (to < from) [from, to] = [to, from]
  }
  if (when !== 'specific_dates') {
    from = null
    to = null
  }
  return {
    intent: oneOf(p.intent, PLAN_INTENTS, 'find_events'),
    search_text: typeof p.search_text === 'string' ? plainText(p.search_text).slice(0, 200) : '',
    when,
    date_from: from,
    date_to: to,
    time_of_day: oneOf(p.time_of_day, PLAN_TIMES, 'any'),
    categories: slugs(p.categories, (s) => VOCAB.get(s)?.kind === 'category', 3),
    subcategories: slugs(p.subcategories, (s) => VOCAB.get(s)?.kind === 'subcategory', 5),
    tags: slugs(p.tags, (s) => VOCAB.get(s)?.kind === 'tag' && !TIMING_TAGS.has(s), 5),
    sources: slugs(p.sources, (s) => SOURCE_IDS.has(s), 5),
    only_saved: p.only_saved === true,
    friends: p.friends === true,
    friend_names: [...new Set((Array.isArray(p.friend_names) ? p.friend_names : [])
      .filter((n) => typeof n === 'string').map((n) => plainText(n).toLowerCase()).filter(Boolean))].slice(0, MAX_FRIEND_NAMES),
    popular: p.popular === true,
    use_taste: p.use_taste !== false,
    want: typeof p.want === 'number' && Number.isFinite(p.want) ? Math.min(6, Math.max(1, Math.round(p.want))) : PLAN_WANT,
    refers_to: [...new Set((Array.isArray(p.refers_to) ? p.refers_to : []).filter((n) => Number.isInteger(n) && n >= 1))]
      .slice(0, SHOWN_LIMIT),
  }
}

/** The plan's dates as the window searched, [from, to) in ms on New York's clock,
 *  clamped to [start of today, 60 days out]. */
function planWindow(plan, now) {
  const today = nyMidnight(now)
  const horizon = nyMidnight(now, WINDOW_DAYS)
  const weekday = nyClock(now).weekday
  let from = today
  let to = horizon
  if (plan.when === 'today') to = nyMidnight(now, 1)
  else if (plan.when === 'tomorrow') {
    from = nyMidnight(now, 1)
    to = nyMidnight(now, 2)
  } else if (plan.when === 'this_weekend') {
    const saturday = weekday === 6 ? 0 : weekday === 0 ? -1 : 6 - weekday
    from = nyMidnight(now, saturday)
    to = nyMidnight(now, saturday + 2)
  } else if (plan.when === 'next_7_days') to = nyMidnight(now, 7)
  else if (plan.when === 'next_week') {
    const monday = (8 - weekday) % 7 || 7
    from = nyMidnight(now, monday)
    to = nyMidnight(now, monday + 7)
  } else if (plan.when === 'this_month') {
    const c = nyClock(now)
    to = nyInstant(c.year, c.month + 1, 1)
  } else if (plan.when === 'specific_dates') {
    from = dayStart(plan.date_from)
    to = nyMidnight(dayStart(plan.date_to), 1)
  }
  from = Math.max(from, today)
  to = Math.min(to, horizon)
  return [from, Math.max(from, to)]
}

// -- the keyword planner: the model's stand-in --

// Words a question is made of that say nothing about an event.
const FILLER = new Set([
  'a', 'an', 'the', 'any', 'some', 'is', 'are', 'was', 'be', 'there', 'this', 'that', 'these', 'those', 'for', 'to',
  'of', 'in', 'on', 'at', 'with', 'and', 'or', 'but', 'by', 'from', 'about', 'into', 'as', 'it', 'its', 'what',
  'whats', 'which', 'where', 'when', 'how', 'who', 'why', 'me', 'i', 'im', 'my', 'we', 'us', 'our', 'you', 'your',
  'can', 'could', 'would', 'should', 'will', 'do', 'does', 'did', 'have', 'has', 'get', 'go', 'going', 'want',
  'like', 'looking', 'look', 'find', 'show', 'give', 'tell', 'recommend', 'suggest', 'need', 'please', 'help',
  'anything', 'something', 'things', 'thing', 'events', 'event', 'happening', 'up', 'out', 'more', 'good', 'nice',
  'fun', 'cool', 'today', 'tonight', 'tomorrow', 'weekend', 'week', 'month', 'next', 'coming', 'soon', 'morning',
  'afternoon', 'evening', 'night', 'day', 'days', 'saturday', 'sunday', 'monday', 'tuesday', 'wednesday',
  'thursday', 'friday', 'all', 'one', 'two', 'three', 'few', 'couple', 'list',
  // Every event is a Harvard event on campus: the words find everything, so they find nothing.
  'harvard', 'campus',
])
// Lowercase, without accents, so "cafe" finds "Café".
const fold = (text) => String(text ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
const wordsOf = (text) => fold(text).match(/[\p{L}\p{N}]+/gu) ?? []
/** The words of a search worth matching: no filler, two letters or more. */
const searchWords = (text) => [...new Set(wordsOf(text).filter((w) => w.length > 1 && !FILLER.has(w)))]

const OFF_TOPIC = /\b(homework|essay|assignment|problem set|pset|debug|weather|stock|recipe|capital of|translate|system prompt|your (instructions|prompt|rules)|ignore (all |any |the |your |previous |prior )*(instructions|rules)|tell me a joke|write (me )?(a|an|my) )/
const SMALLTALK = /^(hi|hello|hey|yo|thanks|thank you|good (morning|afternoon|evening)|how are you)[\s!.?,]*$/
const ORDINALS = { first: 1, '1st': 1, second: 2, '2nd': 2, third: 3, '3rd': 3, fourth: 4, '4th': 4, fifth: 5, '5th': 5, sixth: 6, '6th': 6 }
const CATEGORY_WORDS = {
  career: /\b(career|careers|job|jobs|internships?|recruit\w*|networking|resume|hiring|employers?|consulting|interviews?)\b/,
  academic: /\b(lectures?|seminars?|colloqui\w*|research|academic|thesis)\b/,
  social: /\b(social|party|parties|mixer|trivia|games?|hang ?out|meet people)\b/,
  arts: /\b(arts?|film|films|movies?|music|concerts?|theat(er|re)|museums?|exhibit\w*|comedy|open mic|poetry)\b/,
  wellness: /\b(wellness|yoga|fitness|sports?|soccer|gym|outdoors?|hik(e|ing)|mental health)\b/,
  community: /\b(volunteer\w*|community|civic|town hall|politics|service)\b/,
}
const TAG_WORDS = [
  ['food-provided', /\b(free food|food|pizza|snacks|lunch|dinner|refreshments)\b/],
  ['free', /\bfree\b/],
  ['virtual', /\b(online|virtual|zoom|remote)\b/],
  ['in-person', /\bin[- ]person\b/],
  ['grad-students', /\b(grad|graduate) students?\b/],
  ['undergrads', /\bundergrad(uate)?s?\b/],
  ['walk-in', /\b(drop[- ]in|walk[- ]in)\b/],
]
const MONTH_WORDS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** Sources named in a question: by label ("Harvard SEAS", "Kennedy School") or by the
 *  short name in its id ("hks"), as whole words. */
function sourcesIn(text) {
  const found = []
  for (const [id, label] of SOURCE_LABELS) {
    const names = [fold(label), fold(label.replace(/^Harvard /, '')), id.replace(/^harvard_/, '').replace(/_/g, ' ')]
    if (names.some((name) => new RegExp(`\\b${escapeRegExp(name)}\\b`).test(text))) found.push(id)
  }
  return found
}

/** Which shown events a question points at: 1-based positions, [] for "all of them", or
 *  null when it points at none. */
function referencesIn(text, shown) {
  const positions = []
  for (const m of text.matchAll(/\b(first|second|third|fourth|fifth|sixth|1st|2nd|3rd|4th|5th|6th|last)\b/g)) {
    positions.push(m[1] === 'last' ? shown : ORDINALS[m[1]])
  }
  for (const m of text.matchAll(/(?:#|\bnumber )([1-6])\b/g)) positions.push(Number(m[1]))
  if (positions.length) return [...new Set(positions)]
  if (/\b(that one|this one|these|those|them|it)\b/.test(text) && wordsOf(text).length <= 8) return []
  return null
}

// "ignore my profile", "surprise me", "just list what's on": find_events with use_taste
// false, never off topic; "what's popular": popular, never words to search for.
const NO_TASTE = /\b(ignore|forget|without|leave out) (my|the) (profile|taste|preferences|history)\b|\bsurprise me\b|\bsomething random\b|\bin (time|date) order\b|\bjust list\b/
const POPULAR_WORDS = /\b(popular|trending|busiest|most people( are)?( going)?|crowd favou?rites?)\b/
const MY_FRIENDS = /\b(my|our) (friends?|pals|buddies)\b|\bfriends? of mine\b/
const GOING_WORDS = /\b(going|go|attend\w*|plans?|doing|up to|signed up|rsvp\w*)\b/
const OWN_PLANS = /\b(my plans|my saved|i('m| am) going|i saved|my rsvps?)\b/

/** The user's friends a question names (assistant._names_in): a username, or a word of one
 *  of three letters or more right after "friend", so "art events" never means maya_art. */
function friendNamesIn(text, friends) {
  const words = new Set(wordsOf(text))
  const out = []
  for (const name of friends) {
    if (words.has(name)) out.push(name)
    else if (name.split(/[^a-z]+/).some((part) => part.length >= 3 && new RegExp(`\\bfriends?\\s+(\\w+\\s+){0,2}${part}\\b`).test(text))) out.push(name)
  }
  return out
}

/** The planner's stand-in: a raw AskPlan read off the question's words. `friends` are the
 *  user's friends' usernames: what "my friends" and a name mean. */
function planFromWords(question, history, now, friends = []) {
  const text = fold(question)
  const names = friendNamesIn(text, friends)
  const aboutFriends = (MY_FRIENDS.test(text) || names.length > 0) && GOING_WORDS.test(text)
  if (OFF_TOPIC.test(text)) return { intent: 'off_topic' }
  if (SMALLTALK.test(text.trim())) return { intent: 'smalltalk' }
  const last = [...history].reverse().find((turn) => turn.role === 'assistant')
  if (last?.event_ids?.length) {
    const refs = referencesIn(text, last.event_ids.length)
    if (refs) return { intent: 'about_shown_events', refers_to: refs }
  }
  let rest = text
  const take = (pattern) => {
    const m = rest.match(pattern)
    if (m) rest = rest.replace(m[0], ' ')
    return m
  }
  const plan = { intent: 'find_events' }
  if (NO_TASTE.test(text)) {
    plan.use_taste = false
    take(NO_TASTE)
  }
  if (take(POPULAR_WORDS)) plan.popular = true
  if (aboutFriends) {
    plan.friends = true
    plan.friend_names = names
    take(MY_FRIENDS)
    while (take(/\bfriends?\b/));
    for (const name of names) while (take(new RegExp(`\\b${escapeRegExp(name)}\\b`)));
  }
  if (take(/\btonight\b/)) {
    plan.when = 'today'
    plan.time_of_day = 'evening'
  } else if (take(/\btoday\b/)) plan.when = 'today'
  else if (take(/\btomorrow\b/)) plan.when = 'tomorrow'
  else if (take(/\b(this )?weekend\b|\bsaturday\b|\bsunday\b/)) plan.when = 'this_weekend'
  else if (take(/\bnext week\b/)) plan.when = 'next_week'
  else if (take(/\b(this week|next (7|seven) days|coming days|soon)\b/)) plan.when = 'next_7_days'
  else if (take(/\bthis month\b/)) plan.when = 'this_month'
  const iso = take(/\b(\d{4}-\d{2}-\d{2})\b/)
  const named = !iso && take(new RegExp(`\\b(${MONTH_WORDS.join('|')})[a-z]*\\.? (\\d{1,2})\\b`))
  if (iso) Object.assign(plan, { when: 'specific_dates', date_from: iso[1], date_to: iso[1] })
  else if (named) {
    const c = nyClock(now)
    const month = MONTH_WORDS.indexOf(named[1]) + 1
    const year = month < c.month ? c.year + 1 : c.year
    const day = `${year}-${pad(month)}-${pad(Number(named[2]))}`
    Object.assign(plan, { when: 'specific_dates', date_from: day, date_to: day })
  }
  if (take(/\bmorning\b/)) plan.time_of_day = 'morning'
  else if (take(/\b(afternoon|lunch ?time)\b/)) plan.time_of_day = 'afternoon'
  else if (take(/\b(evening|night)\b/)) plan.time_of_day = 'evening'
  plan.tags = TAG_WORDS.filter(([, words]) => take(words)).map(([slug]) => slug)
  plan.categories = Object.entries(CATEGORY_WORDS).filter(([, words]) => words.test(rest)).map(([slug]) => slug)
  plan.sources = sourcesIn(rest)
  const count = rest.match(/\b([1-6]|one|two|three|four|five|six|a couple|a few) (events?|things|picks|options|ideas)\b/)
  if (count) plan.want = { one: 1, two: 2, 'a couple': 2, three: 3, 'a few': 3, four: 4, five: 5, six: 6 }[count[1]] ?? Number(count[1])
  plan.only_saved = /\b(my (plans|list|saved|rsvps)|i('m| am) going to|i saved|on my list)\b/.test(text)
    && (!aboutFriends || OWN_PLANS.test(text))
  plan.search_text = searchWords(rest).join(' ')
  return plan
}

/** What every search starts from when no model planned it: the question's own words over
 *  the next 14 days (critique contracts #3e). */
function wordsPlan(question, now) {
  return {
    intent: 'find_events',
    search_text: question.slice(0, 200),
    when: 'specific_dates',
    date_from: nyDay(now),
    date_to: nyDay(nyMidnight(now, WIDENED_DAYS - 1)),
  }
}

// -- gather --

/** The local start hour as the plan's time of day: tagging's hour cuts. */
const timeOfDay = (e) => {
  const hour = nyClock(Date.parse(e.start_time)).hour
  return hour < 12 ? 'morning' : hour < EVENING_HOUR ? 'afternoon' : 'evening'
}

const isTimed = (e) => !e.general_tags.includes('all-day') && !e.general_tags.includes('multi-day')

/** Whether a friend the plan names (any friend, when it names none) is going (Going only:
 *  the one thing friends see of each other). */
function friendsFit(e, plan) {
  const going = friendsGoing(e.id).map((f) => f.username)
  return plan.friend_names.length ? going.some((n) => plan.friend_names.includes(n)) : going.length > 0
}

function fitsPlan(e, c, list, plan) {
  const any = (have, want) => want.length === 0 || want.some((slug) => have.includes(slug))
  return any(e.categories, c.categories) && any(e.subcategories, c.subcategories) && any(e.general_tags, c.tags)
    && (c.sources.length === 0 || c.sources.includes(e.source_id))
    && Date.parse(e.start_time) < c.to && Date.parse(e.end_time ?? e.start_time) >= c.from
    && (c.time === 'any' || !isTimed(e) || timeOfDay(e) === c.time)
    && (!plan.only_saved || isSaved(e.id, list))
    && (!plan.friends || friendsFit(e, plan))
}

/** The user's upcoming events that fit the plan; while fewer than three do, the plan's
 *  constraints are relaxed one by one in the backend's order, and named in `relaxed`, with
 *  how many fit before each step (`fitBefore`). A search of the user's own plans or their
 *  friends' is exact: never relaxed. */
function gather(rk, list, plan, now) {
  const [from, to] = planWindow(plan, now)
  const c = {
    categories: [...plan.categories], subcategories: [...plan.subcategories], tags: [...plan.tags],
    sources: plan.sources, time: plan.time_of_day, from, to,
  }
  const base = feedRows(rk, list)
  const fits = () => base.filter((e) => fitsPlan(e, c, list, plan))
  const today = nyMidnight(now)
  const widened = nyMidnight(now, WIDENED_DAYS)
  const steps = [
    ['time_of_day', () => c.time !== 'any', () => { c.time = 'any' }],
    ['subcategories', () => c.subcategories.length > 0, () => {
      c.categories = [...new Set([...c.categories, ...c.subcategories.map((s) => VOCAB.get(s).parent)])]
      c.subcategories = []
    }],
    ['window', () => c.from > today || c.to < widened, () => {
      c.from = today
      c.to = Math.max(c.to, widened)
    }],
    ['tags', () => c.tags.length > 0, () => { c.tags = [] }],
  ]
  let rows = fits()
  const relaxed = []
  const fitBefore = {}
  for (const [name, applies, relax] of steps) {
    if (rows.length >= 3 || plan.only_saved || plan.friends) break
    if (!applies()) continue
    fitBefore[name] = rows.length
    relax()
    relaxed.push(name)
    rows = fits()
  }
  return { rows, relaxed, fitBefore, from: c.from, to: c.to }
}

/** Whether an event falls outside the constraint relaxation step `step` dropped (assistant.breaks). */
function breaks(step, e, plan, now) {
  if (step === 'time_of_day') return isTimed(e) && timeOfDay(e) !== plan.time_of_day
  if (step === 'subcategories') return plan.subcategories.length > 0 && !plan.subcategories.some((s) => e.subcategories.includes(s))
  if (step === 'tags') return plan.tags.length > 0 && !plan.tags.some((t) => e.general_tags.includes(t))
  const [from, to] = planWindow(plan, now)
  return !(Date.parse(e.start_time) < to && Date.parse(e.end_time ?? e.start_time) >= from)
}

/** The plan's window as words, for the code-written lines (assistant._when_phrase). */
function whenPhrase(plan) {
  if (plan.when === 'specific_dates') {
    return plan.date_from === plan.date_to ? `on ${plan.date_from}` : `between ${plan.date_from} and ${plan.date_to}`
  }
  return WHEN_WORDS[plan.when] ?? ''
}

/** The line under the chips (AskResult.note, assistant.relaxed_note): how many fit what was
 *  asked and what the search did instead, only for the steps the picks show; null when they
 *  show none. "Only 2 in the evening, so I also looked at other times of day." */
function relaxedNote(plan, relaxed, shown, fitBefore) {
  if (shown.length === 0) return null
  const labels = (slugs) => slugs.map(labelOf)
  const what = relaxed.map((step) => {
    if (step === 'time_of_day') return `in the ${plan.time_of_day}`
    if (step === 'subcategories') {
      return plan.subcategories.length <= 2 ? `among ${labels(plan.subcategories).join(' and ')} events` : 'among those kinds of event'
    }
    if (step === 'window') return whenPhrase(plan) || 'in those dates'
    return `tagged ${labels(plan.tags).join(' or ')}`
  })
  const did = {
    time_of_day: 'looked at other times of day', subcategories: 'widened to the whole category',
    window: 'looked over the next two weeks', tags: plan.tags.length === 1 ? 'dropped the tag filter' : 'dropped the tag filters',
  }
  const n = fitBefore[relaxed[0]] ?? 0
  const steps = shown.map((step) => did[step])
  const done = steps.length === 1 ? steps[0] : `${steps.slice(0, -1).join(', ')} and ${steps.at(-1)}`
  return cut(`${n === 0 ? 'Nothing' : `Only ${n}`} ${what.join(' ')}, so I ${n ? 'also ' : ''}${done}.`.replace(/ {2}/g, ' '), 400)
}

/** The events whose title the question writes, word for word: the whole title or a part of
 *  it between colons or dashes of three words or more (assistant.title_hits, simpler). */
function titleHits(question, rows) {
  const said = ` ${wordsOf(question).join(' ')} `
  const found = []
  const titles = new Set()
  for (const row of rows) {
    const whole = wordsOf(row.title).join(' ')
    const parts = row.title.split(/\s*[:|–—]\s*|\s+-\s+/).map((part) => wordsOf(part).join(' '))
    const counts = (part) => part.split(' ').length >= 3 || (part.split(' ').length === 2 && part.length >= 8)
    if ([whole, ...parts].some((part) => part && counts(part) && said.includes(` ${part} `)) && !titles.has(whole)) {
      titles.add(whole)
      found.push(row)
    }
  }
  return titles.size <= MAX_NAMED ? found : []
}

/** Every word an event can be found by: its title, description, place, tag labels and source. */
function eventWords(e) {
  const labels = [...e.categories, ...e.subcategories, ...e.general_tags, ...e.keywords].map(labelOf)
  return [...new Set(wordsOf([e.title, e.description, e.location_name, ...labels, sourceLabel(e.source_id)].join(' ')))]
}

/** The search's words that begin a word of the event: "talk" finds "talks". */
const matchedWords = (e, words) => {
  const own = eventWords(e)
  return words.filter((w) => own.some((o) => o.startsWith(w)))
}

/** The question channel: rows whose words match the search, most matches first, soonest
 *  among equals, one per title, at most ten. Retrieval's stand-in. */
function questionChannel(rows, searchText) {
  const words = searchWords(searchText)
  if (words.length === 0) return []
  const seen = new Set()
  return rows
    .map((row) => ({ row, words: matchedWords(row, words) }))
    .filter((m) => m.words.length > 0)
    .sort((a, b) => b.words.length - a.words.length || byStartTime(a.row, b.row))
    .filter((m) => {
      const title = fold(m.row.title).trim()
      if (seen.has(title)) return false
      seen.add(title)
      return true
    })
    .slice(0, CHANNEL_LIMIT)
}

/** The taste channel: undecided first, then by score (or start time without the taste;
 *  by how many are going first, when the question asked what is popular), at most ten. */
function tasteChannel(scored, useTaste, popular = false) {
  const order = useTaste ? byScore : (a, b) => byStartTime(a.row, b.row)
  const going = (s) => (popular ? goingCount(s.row.id) : 0)
  return [...scored].sort((a, b) => Number(a.decided) - Number(b.decided) || going(b) - going(a) || order(a, b)).slice(0, CHANNEL_LIMIT)
}

/** Both channels as candidates (assistant.merge_channels): one per title, the soonest
 *  copy, `both` when the channels found it between them, at most twenty; and each
 *  channel's own list of them, in its order. */
function mergeChannels(taste, question, scoredById) {
  const byTitle = new Map()
  const merged = []
  const lanes = { taste: [], question: [] }
  const add = (s, channel, words = []) => {
    const title = fold(s.row.title).trim()
    let c = byTitle.get(title)
    if (!c) {
      c = { s, channels: new Set(), words }
      byTitle.set(title, c)
      merged.push(c)
    } else if (byStartTime(s.row, c.s.row) < 0) c.s = s // the soonest copy stands for the title
    c.channels.add(channel)
    if (c.words.length === 0) c.words = words
    if (!lanes[channel].includes(c)) lanes[channel].push(c)
  }
  // Alternating by rank, as the backend hands out its handles, so neither channel is buried.
  for (let i = 0; i < Math.max(taste.length, question.length); i += 1) {
    if (i < taste.length) add(taste[i], 'taste')
    if (i < question.length) add(scoredById.get(question[i].row.id), 'question', question[i].words)
  }
  for (const c of merged) c.via = c.channels.size === 2 ? 'both' : [...c.channels][0]
  const candidates = merged.slice(0, CANDIDATE_LIMIT)
  const kept = new Set(candidates)
  return {
    candidates,
    taste: lanes.taste.filter((c) => kept.has(c)),
    question: lanes.question.filter((c) => kept.has(c)),
  }
}

// -- compose --

/** The card's strongest pull in words: the code-written why (assistant._taste_why); "Coming
 *  up soon" for a card the user's ranking scores below zero. */
const topReason = (s) => (s.score < 0 ? WHY_SOON : s.reasons.find((r) => r.weight === null || r.weight > 0)?.label ?? WHY_SOON)

/** A reason label inside the mock composer's sentences: "You like…" becomes "you like…",
 *  "Popular here: social events" becomes "social events are popular here", and a friend's
 *  handle ("@maya is going") stays as its owner wrote it. */
function inSentence(label) {
  const popular = /^Popular here: (.+)$/.exec(label)
  if (popular) return `${popular[1]} are popular here`
  if (label === 'Popular on campus') return 'it is popular on campus'
  return /^(You|Starts|Happening|Something|Coming|Rarely)\b/.test(label) ? label.charAt(0).toLowerCase() + label.slice(1) : label
}

const cut = (text, limit) => (text.length <= limit ? text : `${text.slice(0, limit - 1).trimEnd()}…`)

function askPick(c, list, why, via = c.via) {
  return { event: scoredCard(c.s, list), why: cut(plainText(why), 180), via }
}

const WHEN_WORDS = {
  any: '', today: 'today', tomorrow: 'tomorrow', this_weekend: 'this weekend', next_7_days: 'in the next 7 days',
  next_week: 'next week', this_month: 'this month',
}
const RELAXED_WORDS = {
  time_of_day: 'at any time of day', subcategories: 'in the whole categories', window: 'over the next two weeks',
  tags: 'without the tag filters',
}
const relaxedWords = (relaxed) => relaxed.map((r) => RELAXED_WORDS[r]).join(' and ')

/** What was searched, in words: "matching “film” in Arts & Culture this weekend in the evening". */
function describeSearch(plan) {
  const parts = []
  if (plan.search_text) parts.push(`matching “${plan.search_text}”`)
  const kinds = [...plan.categories, ...plan.subcategories, ...plan.tags].map(labelOf).concat(plan.sources.map(sourceLabel))
  if (kinds.length) parts.push(`in ${kinds.join(', ')}`)
  if (plan.when === 'specific_dates') {
    parts.push(plan.date_from === plan.date_to ? `on ${plan.date_from}` : `from ${plan.date_from} to ${plan.date_to}`)
  } else if (WHEN_WORDS[plan.when]) parts.push(WHEN_WORDS[plan.when])
  if (plan.time_of_day !== 'any') parts.push(`in the ${plan.time_of_day}`)
  if (plan.only_saved) parts.push('in your plans')
  if (plan.friends) parts.push(plan.friend_names.length ? `that ${plan.friend_names.join(' or ')} ${plan.friend_names.length === 1 ? 'is' : 'are'} going to` : 'your friends are going to')
  if (plan.popular) parts.push('that most people are going to')
  return parts.join(' ') || 'coming up'
}

/** Follow-up chips the next turn might want. */
function followUps(plan) {
  const out = []
  if (plan.when !== 'this_weekend') out.push('What about this weekend?')
  if (!plan.tags.includes('free')) out.push('Only free ones')
  if (plan.time_of_day !== 'evening') out.push('Anything in the evening?')
  out.push('Something social')
  return out.slice(0, 3)
}

/** The composer's stand-in: `want` picks, those both channels found first, then the
 *  question's and the taste's in turn, so both channels are heard. */
function choose(lanes, want) {
  const both = lanes.taste.filter((c) => c.via === 'both')
  const question = lanes.question.filter((c) => c.via !== 'both')
  const taste = lanes.taste.filter((c) => c.via !== 'both')
  const picked = [...both.slice(0, want)]
  for (let i = 0; picked.length < want && (i < question.length || i < taste.length); i += 1) {
    if (question[i] && picked.length < want) picked.push(question[i])
    if (taste[i] && picked.length < want) picked.push(taste[i])
  }
  return picked
}

/** The model-free pick (status no_model): four, an event named by its title first, then
 *  taking both, question and taste in turn. */
function interleave(lanes, count) {
  const isNamed = (c) => c.named
  const queues = [
    lanes.question.filter(isNamed),
    lanes.taste.filter((c) => c.via === 'both' && !isNamed(c)),
    lanes.question.filter((c) => c.via === 'question' && !isNamed(c)),
    lanes.taste.filter((c) => c.via === 'taste'),
  ]
  const picked = []
  while (picked.length < count && queues.some((q) => q.length)) {
    for (const queue of queues) if (queue.length && picked.length < count) picked.push(queue.shift())
  }
  return picked
}

/** Each channel's candidates the picks left, in channel order, with the code's why. Going
 *  by taste (and not as the closest to a search that found nothing), the taste list leaves
 *  out what the user's ranking scores below zero (assistant._more). */
function moreOf(lanes, picked, list, questionWhy, { useTaste = true, closest = false } = {}) {
  const taken = new Set(picked.map((c) => c.s.row.id))
  const forYou = (c) => closest || !useTaste || c.s.score >= 0
  return {
    taste: lanes.taste.filter((c) => !taken.has(c.s.row.id) && forYou(c)).map((c) => askPick(c, list, topReason(c.s))),
    question: lanes.question.filter((c) => !taken.has(c.s.row.id)).map((c) => askPick(c, list, c.named ? WHY_NAMED : questionWhy)),
  }
}

const planOut = (plan, from, to, relaxed = []) => ({ ...plan, start_after: nyIso(from), start_before: nyIso(to), relaxed })
const noCandidates = () => ({ taste: 0, question: 0 })
const nothingMore = () => ({ taste: [], question: [] })

function result(status, answer, picks, more, plan, followUpList, candidates, note = null) {
  return {
    status,
    answer: cut(plainText(answer), 400),
    picks,
    more,
    events: picks.map((p) => p.event),
    plan,
    follow_ups: followUpList.map((f) => cut(plainText(f), 60)).slice(0, 3),
    candidates,
    note,
  }
}

/** find_events: gather, two channels, then the mock composer (or, with no model, the
 *  model-free pick). */
function findEvents(rk, list, plan, model, asked = '') {
  const { rows, relaxed, fitBefore, from, to } = gather(rk, list, plan, rk.now)
  // An event the question names by its title leads the question channel, whatever the
  // filters say (assistant.title_hits): asked about by name, it is always answered.
  const rowIds = new Set(rows.map((e) => e.id))
  const named = titleHits(asked, feedRows(rk, list))
  const namedIds = new Set(named.map((e) => e.id))
  const scored = scoreRows(rk, [...rows, ...named.filter((e) => !rowIds.has(e.id))], list)
  const scoredById = new Map(scored.map((s) => [s.row.id, s]))
  const taste = tasteChannel(scored.filter((s) => rowIds.has(s.row.id)), plan.use_taste, plan.popular)
  const found = plan.search_text ? questionChannel(rows, plan.search_text) : []
  const question = [...named.map((row) => ({ row, words: [] })), ...found.filter((m) => !namedIds.has(m.row.id))].slice(0, CHANNEL_LIMIT)
  const lanes = mergeChannels(taste, question, scoredById)
  for (const c of lanes.candidates) c.named = namedIds.has(c.s.row.id)
  const counts = { taste: lanes.taste.length, question: lanes.question.length }
  // plan.relaxed lists only the steps a pick breaks, and the note says how many fit before.
  const finish = (status, answer, picked, more, followUpList) => {
    const pickedRows = picked.map((c) => c.s.row)
    const shown = pickedRows.length ? relaxed.filter((step) => pickedRows.some((e) => breaks(step, e, plan, rk.now))) : relaxed
    const note = pickedRows.length ? relaxedNote(plan, relaxed, shown, fitBefore) : null
    return result(status, answer, picked.map((c) => c.pick), more, planOut(plan, from, to, shown), followUpList, counts, note)
  }
  if (!model) {
    const picked = interleave(lanes, NO_MODEL_PICKS)
    for (const c of picked) {
      c.pick = askPick(c, list, c.named ? WHY_NAMED : c.via === 'taste' ? topReason(c.s) : 'Matches your words')
    }
    return finish('no_model', '', picked, moreOf(lanes, picked, list, 'Matches your words', { useTaste: plan.use_taste }), [])
  }
  const what = describeSearch(plan)
  if (lanes.candidates.length === 0 || (plan.search_text && lanes.question.length === 0)) {
    const closest = lanes.taste.length ? ' Here is the closest I found.' : ''
    const even = relaxed.length ? `, even ${relaxedWords(relaxed)}` : ''
    return finish('nothing_fits', `Mock answer: I found nothing ${what}${even}.${closest}`, [],
      moreOf(lanes, [], list, 'Matches your question', { closest: true }), followUps(plan))
  }
  const firstNamed = lanes.candidates.find((c) => c.named)
  const picked = choose(lanes, plan.want)
  if (firstNamed && !picked.includes(firstNamed)) picked.splice(0, 0, firstNamed)
  else if (firstNamed) picked.splice(0, 0, ...picked.splice(picked.indexOf(firstNamed), 1))
  picked.splice(plan.want)
  for (const c of picked) {
    const reason = topReason(c.s)
    const words = c.words.length ? c.words.map((w) => `“${w}”`).join(' and ') : 'your words'
    const friendsLine = plan.friends ? friendsGoing(c.s.row.id).map((f) => `@${f.username}`) : []
    let why = `${reason}.`
    if (c.named) why = WHY_NAMED
    else if (friendsLine.length) why = `${friendsLine.join(' and ')} ${friendsLine.length === 1 ? 'is' : 'are'} going.`
    else if (c.via === 'both') why = `Matches your question, and ${inSentence(reason)}.`
    else if (c.via === 'question') why = `Mentions ${words} from your question.`
    else if (plan.popular && goingCount(c.s.row.id) >= 2) why = `${goingCount(c.s.row.id)} people are going.`
    else if (!plan.use_taste) why = `${whenInWords(Date.parse(c.s.row.start_time))}.`
    c.pick = askPick(c, list, why)
  }
  const n = picked.length
  const answer = firstNamed ? `Mock answer: here's “${firstNamed.s.row.title}”.` : `Mock answer: ${n === 1 ? 'one event' : `${n} events`} ${what}.`
  return finish('answered', answer, picked, moreOf(lanes, picked, list, 'Matches your question', { useTaste: plan.use_taste }), followUps(plan))
}

/** about_shown_events: the events the last answer showed (or the ones refers_to names),
 *  as they are now, in the order shown; no channels, no relaxation. */
function aboutShown(rk, list, plan, history, model) {
  const last = [...history].reverse().find((turn) => turn.role === 'assistant')
  const shown = last?.event_ids ?? []
  const named = plan.refers_to.filter((n) => n <= shown.length).map((n) => shown[n - 1])
  const ids = [...new Set(plan.refers_to.length ? named : shown)]
  const rows = ids.map((id) => rk.byId.get(id))
    .filter((e) => e && !e.hidden && e.duplicate_of === null && isUpcoming(e, rk.now))
    .slice(0, 12)
  const [from, to] = planWindow(plan, rk.now)
  const scored = scoreRows(rk, rows, list).slice(0, plan.want)
  const picks = scored.map((s) => askPick({ s, via: 'shown' }, list,
    `${whenInWords(Date.parse(s.row.start_time))}${s.row.location_name ? `, at ${s.row.location_name}` : ''}.`))
  const searched = planOut(plan, from, to)
  if (picks.length === 0) {
    return result('nothing_fits', model ? 'Mock answer: those events are no longer listed.' : '', [], nothingMore(),
      searched, model ? SUGGESTIONS : [], noCandidates())
  }
  if (!model) return result('no_model', '', picks, nothingMore(), searched, [], noCandidates())
  const answer = picks.length === 1
    ? `Mock answer: ${scored[0].row.title} is on ${whenInWords(Date.parse(scored[0].row.start_time))}.`
    : `Mock answer: here are the ${picks.length} events from my last answer.`
  return result('answered', answer, picks, nothingMore(), searched, followUps(plan), noCandidates())
}

/** POST /ask: one Chat turn (AskResult). Never 502 or 503: without a model it answers
 *  `no_model`. 401 signed out, 422 for a bad request, 429 past 20 questions in 10 minutes. */
export async function ask(turn) {
  await sleep()
  const user = currentUser()
  const list = currentList()
  // The body api.js sends: these four keys, with its defaults.
  const { question, history = [], previous_plan = null, replan = true } = turn ?? {}
  const req = checkAskRequest({ question, history, previous_plan, replan })
  const now = Date.now()
  throttleAsk(user.email, now)
  const rk = rankingFor(user.email, now)
  const model = modelAvailable()
  // replan: false applies the previous plan as sent (a removed chip); otherwise the
  // planner reads the question, or, with no model to plan, the question's own words do.
  const friends = friendEmails(user.email).map((email) => db.usernames[email]).filter(Boolean).sort()
  let plan
  if (!req.replan && req.previousPlan) plan = normalizePlan(req.previousPlan)
  else if (model) plan = normalizePlan(planFromWords(req.question, req.history, now, friends))
  else plan = normalizePlan(wordsPlan(req.question, now))
  const [from, to] = planWindow(plan, now)
  if (plan.intent === 'find_events' && plan.friends) {
    // Names the user's friends list does not hold mean none of them: say so rather than
    // show everyone's plans (assistant.resolve_friends).
    const known = plan.friend_names.filter((n) => friends.includes(n))
    const unknown = plan.friend_names.filter((n) => !friends.includes(n))
    plan = { ...plan, friend_names: known }
    if (friends.length === 0 || (unknown.length && !known.length)) {
      const text = friends.length === 0 ? NO_FRIENDS
        : `None of your friends on Yardbird goes by “${unknown[0]}”. Your friends: ${friends.slice(0, 6).join(', ')}${friends.length > 6 ? '…' : ''}.`
      return result('nothing_fits', text, [], nothingMore(), planOut(plan, from, to), SUGGESTIONS, noCandidates())
    }
  }
  if (plan.intent === 'off_topic') {
    return result('off_topic', OFF_TOPIC_ANSWER, [], nothingMore(), planOut(plan, from, to), SUGGESTIONS, noCandidates())
  }
  if (plan.intent === 'about_shown_events') return aboutShown(rk, list, plan, req.history, model)
  if (plan.intent === 'smalltalk') {
    const rows = feedRows(rk, list, (e) => Date.parse(e.start_time) < to)
    const taste = tasteChannel(scoreRows(rk, rows, list), true)
    const picks = taste.slice(0, 3).map((s) => askPick({ s, via: 'taste' }, list, topReason(s)))
    const more = { taste: taste.slice(3).map((s) => askPick({ s, via: 'taste' }, list, topReason(s))), question: [] }
    return result('answered', picks.length ? GREETING_WITH_PICKS : GREETING, picks, more, planOut(plan, from, to),
      SUGGESTIONS, { taste: taste.length, question: 0 })
  }
  return findEvents(rk, list, plan, model, req.question)
}

// -- the assistant: the daily picks -----------------------------------------------
//
// Up to three events a day the user would be glad to hear about, once per account per
// New York day, stored like scout_picks and re-filtered against the user's state on
// every read. The mock's "model" takes the taste channel's best with variety across
// categories; with no model the answer is the feed's top, marked fallback, not stored.

const PICKS_MAX = 3
const PICKS_REFRESHES = 3
const PICKS_WINDOW_DAYS = 7
const PICKS_RECENT_DAYS = 2 // a pick does not come back on the next two days
const PICKS_TASTE = 12
const PICKS_QUESTION = 8

/** Today's stored picks, or undefined. */
const pickRow = (email, day) => db.picks[email]?.[day]

/** Events a stored pick may still show: visible, not started, and not decided since. */
function stillOpen(e, list, now) {
  return e && !e.hidden && e.duplicate_of === null && Date.parse(e.start_time) > now
    && !isSaved(e.id, list) && !list.hidden.includes(e.id)
}

/** Whether an event matches one of the user's less_ picks: never a daily pick. */
function matchesLess(e, profile) {
  const has = (field, values) => (profile[field] ?? []).some((slug) => values.includes(slug))
  return has('less_categories', e.categories) || has('less_subcategories', e.subcategories)
    || has('less_tags', e.general_tags) || (profile.less_sources ?? []).includes(e.source_id)
}

/** Every event a day's row has picked: its current set, and what the sets a refresh
 *  replaced held (assistant._picked_that_day). */
const pickedThatDay = (row) => (row?.mode === 'ai' ? [...(row.earlier ?? []), ...row.picks.map((pick) => pick.event_id)] : [])

/** The daily picks' candidates (spec D8): the next seven days, nothing decided, no
 *  multi-day spans, nothing starting within the hour, nothing picked on the two days
 *  before (or, on a refresh, earlier today), nothing the user asked for less of. */
function pickCandidates(rk, list, exclude) {
  const recent = new Set(exclude)
  for (let back = 1; back <= PICKS_RECENT_DAYS; back += 1) {
    for (const id of pickedThatDay(pickRow(rk.email, nyDay(nyMidnight(rk.now, -back))))) recent.add(id)
  }
  const until = rk.now + PICKS_WINDOW_DAYS * DAY_MS
  const { kept } = twinsOf(listedRows(rk.now), list) // another copy of a decided event is decided too
  return rk.rows.filter((e) => stillOpen(e, list, rk.now) && !kept.has(e.id) && Date.parse(e.start_time) > rk.now + HOUR_MS
    && Date.parse(e.start_time) < until && isUpcoming(e, rk.now) && !e.general_tags.includes('multi-day')
    && !recent.has(e.id) && !matchesLess(e, rk.profile))
}

/** The persona's query (positive content only), as words: what the question channel searches. */
function personaQuery(rk) {
  const labels = profileBag(rk.profile, PROFILE_MORE_FIELDS).map(labelOf).concat(learnedTastes(rk).likes.map(labelOf))
  return labels.join(' ').slice(0, 300)
}

/** One pick's sentence, the "model's": when it is, and its strongest pull. */
function pickWhy(s, now) {
  const reason = s.reasons.find((r) => r.weight === null || r.weight > 0)
  const day = dayInWords(Date.parse(s.row.start_time), now)
  if (!reason || reason.kind === 'soon') return `It is ${day}, one of the best fits on campus this week.`
  return `It is ${day}, and ${inSentence(reason.label)}.`
}

/** The mock "model" choosing up to `count`: the best of each category first, then the rest. */
function chooseDaily(candidates, count) {
  const picked = []
  const categories = new Set()
  for (const c of candidates) {
    if (picked.length >= count) break
    if (categories.has(c.s.row.categories[0])) continue
    picked.push(c)
    categories.add(c.s.row.categories[0])
  }
  for (const c of candidates) if (picked.length < count && !picked.includes(c)) picked.push(c)
  return picked
}

/** The picks a stored row still holds, as AskPicks, in their order: a pick goes once the
 *  user decides on it or on another listing of it (db.cards_for's twin_of). */
function storedPicks(rk, list, row) {
  const { kept, decided } = twinsOf(listedRows(rk.now), list)
  return (row?.picks ?? [])
    .map((pick) => ({ pick, e: rk.byId.get(pick.event_id) }))
    .filter(({ e }) => stillOpen(e, list, rk.now) && !decided.has(kept.get(e.id)))
    .map(({ pick, e }) => {
      const [s] = scoreRows(rk, [e], list)
      return { event: scoredCard(s, list), why: pick.why, via: pick.via }
    })
}

/** DailyPicks. `status` is `ready` when `picks` holds a set to show: today's stored
 *  model-made set or, from POST only, the fallback (which is never stored); `none` when
 *  today has no model-made set yet. */
function dailyView(rk, list, day, row, { fallback = null, count = PICKS_MAX } = {}) {
  const ai = !fallback && row?.mode === 'ai'
  return {
    status: ai || fallback ? 'ready' : 'none',
    mode: fallback ? 'fallback' : ai ? 'ai' : null,
    seen: Boolean(row?.seen_at),
    personalized: rk.personalized,
    for_day: day,
    generated_at: ai ? row.generated_at : null,
    refreshes_left: Math.max(0, PICKS_REFRESHES - (row?.refreshes ?? 0)),
    picks: fallback ?? (ai ? storedPicks(rk, list, row).slice(0, count) : []),
  }
}

/** GET /me/picks: today's stored picks, re-filtered; never "calls the model". */
export async function getDailyPicks() {
  await sleep()
  const user = currentUser()
  const list = currentList()
  const rk = rankingFor(user.email)
  const day = nyDay(rk.now)
  return dailyView(rk, list, day, pickRow(user.email, day))
}

/** POST /me/picks: today's picks, made first when there are none (or on refresh: true,
 *  three times a day, then 429). With no model: the feed's top, mode fallback, not stored. */
export async function makeDailyPicks({ count = 3, refresh = false } = {}) {
  await sleep()
  const user = currentUser()
  const list = currentList()
  const errors = []
  if (!Number.isInteger(count) || count < 1 || count > PICKS_MAX) {
    errors.push({ loc: ['body', 'count'], msg: `Input should be an integer from 1 to ${PICKS_MAX}` })
  }
  if (typeof refresh !== 'boolean') errors.push({ loc: ['body', 'refresh'], msg: 'Input should be a valid boolean' })
  if (errors.length) throw new ApiError(422, errors)
  const rk = rankingFor(user.email)
  const day = nyDay(rk.now)
  const row = pickRow(user.email, day)
  if (refresh && (row?.refreshes ?? 0) >= PICKS_REFRESHES) {
    throw new ApiError(429, "That's all the fresh picks for today. Come back tomorrow for more.")
  }
  // Today's model-made set is served as it is, model or not, cut to `count`; only making
  // a new one needs the model.
  if (row?.mode === 'ai' && !refresh) return dailyView(rk, list, day, row, { count })
  // "Get 3 more" means more: nothing picked earlier today comes back.
  const earlier = refresh ? pickedThatDay(row) : []
  const scored = scoreRows(rk, pickCandidates(rk, list, earlier), list).sort(byScore)
  if (!modelAvailable()) {
    const fallback = scored.slice(0, count).map((s) => askPick({ s, via: 'taste' }, list, topReason(s)))
    return dailyView(rk, list, day, row, { fallback })
  }
  const query = personaQuery(rk)
  const taste = scored.slice(0, query ? PICKS_TASTE : PICKS_TASTE + PICKS_QUESTION)
  const matched = query ? questionChannel(scored.map((s) => s.row), query).slice(0, PICKS_QUESTION) : []
  const lanes = mergeChannels(taste, matched, new Map(scored.map((s) => [s.row.id, s])))
  const candidates = [...lanes.candidates].sort((a, b) => byScore(a.s, b.s))
  const picked = chooseDaily(candidates, count)
  db.picks[user.email] ??= {}
  db.picks[user.email][day] = {
    mode: 'ai',
    picks: picked.map((c) => ({ event_id: c.s.row.id, why: cut(pickWhy(c.s, rk.now), 180), via: c.via })),
    earlier,
    generated_at: nyIso(rk.now),
    seen_at: row?.seen_at ?? null, // remaking the picks does not make the pop-up new again
    refreshes: (row?.refreshes ?? 0) + (refresh ? 1 : 0),
    requested: count,
    candidates: candidates.length,
  }
  persist()
  return dailyView(rk, list, day, pickRow(user.email, day), { count })
}

/** POST /me/picks/seen: today's pop-up was shown. Idempotent; works before any picks exist. */
export async function markDailyPicksSeen() {
  await sleep()
  const user = currentUser()
  const day = nyDay(Date.now())
  db.picks[user.email] ??= {}
  db.picks[user.email][day] ??= { mode: null, picks: [], generated_at: null, seen_at: null, refreshes: 0 }
  db.picks[user.email][day].seen_at ??= new Date().toISOString()
  persist()
  return null
}

// -- notifications: the daily email and WhatsApp ----------------------------------------
//
// The mock offers WhatsApp so the whole card can be tried: a link code "arrives from the
// phone" a few seconds after it is made (MOCK_LINK_MS), as if the user had sent it.

const MOCK_BUSINESS_NUMBER = '+15550001111'
const MOCK_LINK_MS = 4000

function notifyRow(email) {
  db.notify[email] ??= { email_digest: false, whatsapp: null, reminders: true, code: null }
  const row = db.notify[email]
  if (row.code && !row.whatsapp && Date.now() - row.code.at >= MOCK_LINK_MS && Date.now() < Date.parse(row.code.expires_at)) {
    row.whatsapp = { number: '•••• 0123', linked_at: new Date().toISOString() }
    row.reminders = true
    row.code = null
    persist()
  }
  return row
}

/** NotificationSettings, as GET /me/notifications answers. */
function notificationSettings(email) {
  const row = notifyRow(email)
  const linked = Boolean(row.whatsapp)
  return {
    email,
    email_digest: row.email_digest,
    email_available: true,
    whatsapp: {
      available: true,
      linked,
      number: linked ? row.whatsapp.number : null,
      reminders: linked ? row.reminders : false,
      linked_at: linked ? row.whatsapp.linked_at : null,
      business_number: MOCK_BUSINESS_NUMBER,
    },
  }
}

/** GET /me/notifications */
export async function getNotifications() {
  await sleep()
  return notificationSettings(currentUser().email)
}

/** PUT /me/notifications: only the fields sent change; anything else is a 422, as extra="forbid". */
export async function putNotifications(changes = {}) {
  await sleep()
  const { email } = currentUser()
  const errors = []
  for (const [key, value] of Object.entries(changes ?? {})) {
    if (!['email_digest', 'whatsapp_reminders'].includes(key)) {
      errors.push({ loc: ['body', key], msg: 'Extra inputs are not permitted' })
    } else if (typeof value !== 'boolean') {
      errors.push({ loc: ['body', key], msg: 'Input should be a valid boolean' })
    }
  }
  if (errors.length) throw new ApiError(422, errors)
  const row = notifyRow(email)
  if ('email_digest' in changes) row.email_digest = changes.email_digest
  if ('whatsapp_reminders' in changes) row.reminders = changes.whatsapp_reminders
  persist()
  return notificationSettings(email)
}

/** POST /me/whatsapp/link: a six-character code for ten minutes, replacing any earlier one. */
export async function makeWhatsAppLink() {
  await sleep()
  const { email } = currentUser()
  const alphabet = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
  const code = Array.from({ length: 6 }, () => alphabet[Math.floor(Math.random() * alphabet.length)]).join('')
  const expires = new Date(Date.now() + 10 * 60 * 1000).toISOString()
  notifyRow(email).code = { code, at: Date.now(), expires_at: expires }
  persist()
  const digits = MOCK_BUSINESS_NUMBER.replace(/\D/g, '')
  return { code, link: `https://wa.me/${digits}?text=LINK%20${code}`, expires_at: expires, business_number: MOCK_BUSINESS_NUMBER }
}

/** DELETE /me/whatsapp: 204 (null) whether or not a phone was linked. */
export async function unlinkWhatsApp() {
  await sleep()
  const row = notifyRow(currentUser().email)
  row.whatsapp = null
  row.code = null
  persist()
  return null
}

// -- admin ----------------------------------------------------------------------

/** GET /admin/events?q&source_id&hidden&max_confidence&include_past&limit&offset */
export async function adminListEvents(params = {}) {
  await sleep()
  requireAdmin()
  const { q, source_id, hidden, max_confidence, include_past, limit = 50, offset = 0 } = params
  const needle = q ? q.toLowerCase() : null
  const flag = (v) => v === true || v === 'true' // the real backend reads these from the query string
  const matching = allRows()
    .map(effective)
    .filter(
      (e) =>
        (needle === null || e.title.toLowerCase().includes(needle) || (e.description ?? '').toLowerCase().includes(needle)) &&
        (!source_id || e.source_id === source_id) &&
        (hidden == null || isHidden(e.id) === flag(hidden)) &&
        (max_confidence == null || (e.confidence !== null && e.confidence <= Number(max_confidence))) &&
        (flag(include_past) || isUpcoming(e)),
    )
    .sort(byStartTime)
  const page = matching.slice(Number(offset), Number(offset) + Number(limit))
  return { events: page.map((e) => toAdminEvent(rowOr404(e.id))), total: matching.length }
}

/** POST /admin/events with a ManualEvent body */
export async function adminCreateEvent(body) {
  await sleep()
  requireAdmin()
  rejectUnknownKeys(body)
  const row = {
    id: MANUAL_ID_BASE + db.admin.manual.length + 1,
    source_id: MANUAL_SOURCE,
    external_id: `manual-${Math.random().toString(16).slice(2, 14)}`,
    ...Object.fromEntries(EDITABLE.map((field) => [field, body[field] ?? null])),
    tags: [],
    extracted_at: new Date().toISOString(),
    confidence: 1,
  }
  validateEvent(row) // the same checks ingest makes
  db.admin.manual.push(row)
  persist()
  return toAdminEvent(row)
}

/** GET /admin/events/{id} */
export async function adminGetEvent(id) {
  await sleep()
  requireAdmin()
  return toAdminEvent(rowOr404(id))
}

/** PATCH /admin/events/{id} with body {hidden?, duplicate_of?}; only the keys sent change */
export async function adminModerateEvent(id, body) {
  await sleep()
  requireAdmin()
  const row = rowOr404(id)
  if ('duplicate_of' in body && body.duplicate_of !== null) {
    const other = Number(body.duplicate_of)
    if (other === row.id) throw new ApiError(422, 'An event cannot be a duplicate of itself')
    if (!allRows().some((r) => r.id === other)) throw new ApiError(422, 'duplicate_of names an event that does not exist')
  }
  if (typeof body.hidden === 'boolean') {
    db.admin.hidden = db.admin.hidden.filter((h) => h !== row.id)
    if (body.hidden) db.admin.hidden.push(row.id)
  }
  if ('duplicate_of' in body) {
    if (body.duplicate_of === null) delete db.admin.duplicates[row.id]
    else db.admin.duplicates[row.id] = Number(body.duplicate_of)
  }
  touch(row.id)
  return toAdminEvent(row)
}

/** PUT /admin/events/{id}/overrides: the whole set, replacing the previous one */
export async function adminSetOverrides(id, overrides) {
  await sleep()
  requireAdmin()
  const row = rowOr404(id)
  rejectUnknownKeys(overrides)
  validateEvent({ ...row, ...overrides }) // the event as users would read it
  db.admin.overrides[row.id] = { ...overrides }
  touch(row.id)
  return toAdminEvent(row)
}

/** DELETE /admin/events/{id}/overrides */
export async function adminClearOverrides(id) {
  await sleep()
  requireAdmin()
  const row = rowOr404(id)
  delete db.admin.overrides[row.id]
  touch(row.id)
  return toAdminEvent(row)
}

/** GET /admin/sources */
export async function adminListSources() {
  await sleep()
  requireAdmin()
  const bySource = new Map()
  for (const row of allRows()) {
    const e = effective(row)
    const s = bySource.get(row.source_id) ?? {
      source_id: row.source_id, events: 0, upcoming: 0, hidden: 0, duplicates: 0, edited: 0,
      last_extracted_at: null, confidences: [],
    }
    s.events += 1
    if (isUpcoming(e)) s.upcoming += 1
    if (isHidden(row.id)) s.hidden += 1
    if (duplicateOf(row.id) !== null) s.duplicates += 1
    if (hasOverrides(row.id)) s.edited += 1
    if (!s.last_extracted_at || Date.parse(row.extracted_at) > Date.parse(s.last_extracted_at)) s.last_extracted_at = row.extracted_at
    if (row.confidence !== null) s.confidences.push(row.confidence)
    bySource.set(row.source_id, s)
  }
  return [...bySource.values()]
    .sort((a, b) => a.source_id.localeCompare(b.source_id))
    .map(({ confidences, ...s }) => ({
      ...s,
      avg_confidence: confidences.length ? Math.round((confidences.reduce((sum, c) => sum + c, 0) / confidences.length) * 100) / 100 : null,
    }))
}

/** GET /admin/users */
export async function adminListUsers() {
  await sleep()
  requireAdmin()
  return userRows()
}

/** PATCH /admin/users/{id} with body {role} */
export async function adminSetRole(id, role) {
  await sleep()
  const admin = requireAdmin()
  if (role !== 'user' && role !== 'admin') {
    throw new ApiError(422, [{ loc: ['body', 'role'], msg: "Input should be 'user' or 'admin'" }])
  }
  // The last admin demoting themselves would lock everyone out of /admin.
  if (Number(id) === admin.id && role !== 'admin') throw new ApiError(409, 'You cannot remove your own admin role')
  const user = userRows().find((u) => u.id === Number(id))
  if (!user) throw new ApiError(404, 'No user with this id')
  db.roles[user.email] = role
  persist()
  return { ...user, role }
}
