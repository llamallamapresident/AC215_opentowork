// The profile: what the onboarding questionnaire asks (/welcome) and what the profile
// page lets the user change later (/profile). Its shape is contracts/profile.schema.json:
// picks only, what the user wants more of (categories, subcategories, tags, sources) and
// each field's less_ twin, what they want less of. One value is never in both: the
// backend answers 422, so setPick keeps the twins apart. Pure helpers and the fixed
// vocabulary the pickers offer; no React, no API.
//
// The choices come straight from the contracts, not from the backend: the taxonomy is
// the file the backend seeds its tags table from, and the targets are the sources the
// extractor reads. A questionnaire should offer the whole vocabulary, not only the tags
// that happen to be on this week's events, so there is no /tags call here. Slugs are
// permanent, so a saved profile never goes stale.
import taxonomy from '../../contracts/taxonomy.json'
import targets from '../../contracts/fixtures/targets.json'
import schema from '../../contracts/profile.schema.json'
import { sourceLabel, tagGroup } from './format.js'

// --- The shape -------------------------------------------------------------------------

/** The four kinds of pick. Each is a field (more of) and its less_ twin (less of). */
export const KINDS = ['categories', 'subcategories', 'tags', 'sources']
export const MORE_FIELDS = KINDS
export const LESS_FIELDS = KINDS.map((kind) => `less_${kind}`)
export const PROFILE_FIELDS = [...MORE_FIELDS, ...LESS_FIELDS]

/** The field that holds a kind's picks on one side: ('tags', 'less') -> 'less_tags'. */
export const fieldOf = (kind, side) => (side === 'less' ? `less_${kind}` : kind)

/** Each field's cap, read from the schema rather than copied, so the form refuses what
 *  the backend would 422 and the two can never drift apart. */
export const LIMITS = Object.fromEntries(PROFILE_FIELDS.map((field) => [field, schema.properties[field].maxItems]))

// --- The vocabulary ----------------------------------------------------------------------

/** The kinds of event a user can pick, each with its subcategories. The fallback category
 *  ("other") is left out: it is where the classifier puts what fits nowhere, not a taste. */
export const CATEGORIES = taxonomy.categories
  .filter((category) => !category.fallback)
  .map(({ slug, label, description, subcategories }) => ({
    slug,
    label,
    description,
    subcategories: subcategories.map((sub) => ({ slug: sub.slug, label: sub.label, description: sub.description })),
  }))

const GENERAL = Object.fromEntries(taxonomy.general.map((tag) => [tag.slug, tag]))

/** General tags as the questionnaire offers them: the taxonomy's slug, a label that reads
 *  well in its sentence ("I'm a… Grad student", "Evenings"), and a plain description. */
function offer(slug, label, description) {
  const tag = GENERAL[slug]
  return { slug, label: label ?? tag.label, description: description ?? tag.description }
}

/** "I'm a…": one audience tag, a single choice. Families & kids is who an event suits,
 *  not who the user is, so it is not offered here. */
export const AUDIENCE = [
  offer('undergrads', 'Undergrad', 'College students working on a first degree.'),
  offer('grad-students', 'Grad student', 'Graduate and professional school students.'),
  offer('faculty-staff', 'Faculty or staff', 'Faculty, researchers and staff.'),
  offer('alumni', 'Alum', 'You graduated and still come back for events.'),
]

/** When they like to go: the rule-assigned timing tags (taxonomy v2). All-day and
 *  multi-day describe an event's shape, not a taste, so they are not offered. */
export const TIMING = [
  offer('morning', 'Mornings', 'Starts before noon.'),
  offer('afternoon', 'Afternoons', 'Starts between noon and 5 pm.'),
  offer('evening', 'Evenings', 'Starts at 5 pm or later.'),
  offer('weekend', 'Weekends', 'Saturdays and Sundays.'),
]

/** How: in person or online. */
export const FORMAT = [
  offer('in-person', 'In person', 'Somewhere you can walk to.'),
  offer('virtual', 'Online', 'Zoom and other online-only events.'),
]

/** What makes an event easy to say yes to: offered as more of, on the profile page. */
export const PERKS = [
  offer('free', 'Free', 'No cost to attend.'),
  offer('food-provided', 'Food provided', 'Food or refreshments are served.'),
  offer('walk-in', 'Walk-ins welcome', 'No registration needed; drop in.'),
]

/** What makes it harder: offered as less of. */
export const HURDLES = [
  offer('registration-required', 'Registration required', 'You have to sign up or RSVP first.'),
  offer('ticketed', 'Ticketed', 'Costs money or needs a paid ticket.'),
]

/** Calendars that list other people's events (the backend's db.AGGREGATOR_SOURCES): the
 *  Harvard Gazette lists every school's. Not an organizer, so not a taste: the ranking
 *  ignores a pick of it (2026-11-18), and the pickers do not offer it. */
export const AGGREGATOR_SOURCES = Object.freeze(['harvard_gazette'])

/** The schools and offices events come from, one per source_id, in the targets' order,
 *  with the short names every page uses (format.js sourceLabel). Aggregators left out; a
 *  saved profile that still holds one lists it with the other picks (otherPicks), so it
 *  can be taken out. */
export const SOURCES = [...new Set(targets.map((target) => target.source_id))]
  .filter((slug) => !AGGREGATOR_SOURCES.includes(slug))
  .map((slug) => ({ slug, label: sourceLabel(slug) }))

/** The general tags each side of the profile page offers. Anything else a saved profile
 *  holds (an older pick, one set through the API) is listed by otherPicks. */
export const TAG_OFFERS = {
  more: [...AUDIENCE, ...TIMING, ...FORMAT, ...PERKS].map((tag) => tag.slug),
  less: [...TIMING, ...FORMAT, ...HURDLES].map((tag) => tag.slug),
}

const SUBCATEGORY_PARENT = Object.fromEntries(
  CATEGORIES.flatMap((category) => category.subcategories.map((sub) => [sub.slug, category.slug])),
)

/** The category a subcategory sits under; undefined for one the taxonomy lacks. */
export const parentOf = (subSlug) => SUBCATEGORY_PARENT[subSlug]

const TOPIC_LABELS = Object.fromEntries([
  ...taxonomy.categories.map((category) => [category.slug, category.label]),
  ...taxonomy.categories.flatMap((category) => category.subcategories.map((sub) => [sub.slug, sub.label])),
  ...taxonomy.general.map((tag) => [tag.slug, tag.label]),
])

/** A pick in words: a source's short name, a taxonomy label, or the slug's words. */
export function pickLabel(kind, slug) {
  if (kind === 'sources') return sourceLabel(slug)
  return TOPIC_LABELS[slug] ?? String(slug).replace(/-/g, ' ')
}

// --- The form and the saved shape ----------------------------------------------------------

/** A profile with nothing in it: every list empty. What the form edits. */
export function emptyProfile() {
  return Object.fromEntries(PROFILE_FIELDS.map((field) => [field, []]))
}

/** The saved profile (possibly {}) -> the form's full shape. Keys the schema does not
 *  have (v1's free text, still in an old browser's memory) are dropped. */
export function fromSaved(saved) {
  const form = emptyProfile()
  for (const field of PROFILE_FIELDS) {
    const value = saved?.[field]
    if (Array.isArray(value)) form[field] = [...new Set(value.map(String))]
  }
  return form
}

/** The form -> what PUT /me/profile gets: empty lists left out (the schema has no nulls),
 *  {} when nothing was picked. */
export function toSaved(form) {
  const out = {}
  for (const field of PROFILE_FIELDS) {
    if (form?.[field]?.length) out[field] = [...form[field]]
  }
  return out
}

/** Whether nothing has been picked. True for a skipped questionnaire. */
export const isEmptyProfile = (profile) => Object.keys(toSaved(profile)).length === 0

/** Whether two profiles say the same thing: the same picks in every field, in any order. */
export function sameProfile(a, b) {
  const left = toSaved(a)
  const right = toSaved(b)
  return PROFILE_FIELDS.every((field) => {
    const x = new Set(left[field] ?? [])
    const y = new Set(right[field] ?? [])
    return x.size === y.size && [...x].every((slug) => y.has(slug))
  })
}

/** How many picks there are on both sides: what "n picks" summaries count. */
export const pickCount = (form) => PROFILE_FIELDS.reduce((n, field) => n + (form?.[field]?.length ?? 0), 0)

// --- Picking --------------------------------------------------------------------------------

/** Which list a slug is in: 'more', 'less', or null. */
export function pickSide(form, kind, slug) {
  if (form[fieldOf(kind, 'more')].includes(slug)) return 'more'
  if (form[fieldOf(kind, 'less')].includes(slug)) return 'less'
  return null
}

/** Whether a list is full: nothing more can go in it until something comes out. */
export const isFull = (form, field) => form[field].length >= LIMITS[field]

/**
 * Put `slug` in the kind's More of list ('more'), its Less of list ('less'), or neither
 * (null). It always leaves the twin list, so one value is never in a field and its less_
 * twin at once (the backend's 422). A list that is full stays as it was (the form is
 * returned unchanged), as does a pick already where it is asked to be.
 *
 * A category leaving More of takes its More of subcategories with it: the form shows
 * those under a picked category, so a hidden pick would be impossible to take back.
 */
export function setPick(form, kind, slug, side) {
  const current = pickSide(form, kind, slug)
  if (current === side) return form
  if (side && isFull(form, fieldOf(kind, side))) return form
  const next = { ...form }
  for (const s of ['more', 'less']) {
    const field = fieldOf(kind, s)
    if (next[field].includes(slug)) next[field] = next[field].filter((item) => item !== slug)
  }
  if (side) next[fieldOf(kind, side)] = [...next[fieldOf(kind, side)], slug]
  if (kind === 'categories' && current === 'more') {
    next.subcategories = next.subcategories.filter((sub) => parentOf(sub) !== slug)
  }
  return next
}

/** A chip's tap: on in `side`'s list if it was not, off if it was. */
export function togglePick(form, kind, slug, side) {
  return setPick(form, kind, slug, pickSide(form, kind, slug) === side ? null : side)
}

const AUDIENCE_SLUGS = AUDIENCE.map((tag) => tag.slug)

/** The "I'm a…" answer: the first audience tag in the More of tags, or null. */
export const audienceOf = (form) => form.tags.find((slug) => AUDIENCE_SLUGS.includes(slug)) ?? null

/** Answer "I'm a…" with one audience slug (null clears it): the others leave the tags,
 *  so it stays a single choice even over a profile saved with two. */
export function setAudience(form, slug) {
  const others = form.tags.filter((tag) => AUDIENCE_SLUGS.includes(tag) && tag !== slug)
  let next = others.length ? { ...form, tags: form.tags.filter((tag) => !others.includes(tag)) } : form
  next = slug ? setPick(next, 'tags', slug, 'more') : next
  return next
}

/** The categories whose subcategory group shows on one side: the picked ones (More of
 *  picks reveal theirs; Less of offers "Within <category>, skip…" under each More of
 *  pick), and any category with a subcategory already in that list, so no saved pick is
 *  ever out of sight. In taxonomy order. */
export function subcategoryGroups(form, side) {
  const subs = form[fieldOf('subcategories', side)]
  return CATEGORIES.filter(
    (category) => form.categories.includes(category.slug) || subs.some((sub) => parentOf(sub) === category.slug),
  )
}

/**
 * The picks a saved profile holds that the pickers do not offer: the fallback category,
 * a general tag such as families-kids or open-to-public (picked through the API, or under
 * an older questionnaire), a source that is no longer a target. The profile page lists
 * them so they can still be taken out; nothing is dropped behind the user's back.
 * [{kind, side, slug, label}]
 */
export function otherPicks(form) {
  const offered = {
    categories: { more: CATEGORIES.map((c) => c.slug), less: CATEGORIES.map((c) => c.slug) },
    subcategories: { more: Object.keys(SUBCATEGORY_PARENT), less: Object.keys(SUBCATEGORY_PARENT) },
    tags: TAG_OFFERS,
    sources: { more: SOURCES.map((s) => s.slug), less: SOURCES.map((s) => s.slug) },
  }
  const out = []
  for (const side of ['more', 'less']) {
    for (const kind of KINDS) {
      for (const slug of form[fieldOf(kind, side)]) {
        if (!offered[kind][side].includes(slug)) out.push({ kind, side, slug, label: pickLabel(kind, slug) })
      }
    }
  }
  return out
}

// --- The quiz's draft -------------------------------------------------------------------------

// The quiz in progress, per account and run ('first' or 'redo'), in sessionStorage: a
// reload of /welcome lost every pick, and Finish then saved an empty profile.
const draftKey = (user, run) => `yardbird.quiz.${run}.${String(user ?? '').toLowerCase()}`

/** The kept draft, {form, step}, or null. Anything unreadable counts as none. */
export function loadQuizDraft(user, run) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(draftKey(user, run)) ?? 'null')
    if (!saved || typeof saved !== 'object' || !saved.form) return null
    const step = Number.isInteger(saved.step) && saved.step >= 0 ? saved.step : 0
    return { form: fromSaved(saved.form), step }
  } catch {
    return null
  }
}

/** Keep the quiz's answers and step for a reload. */
export function saveQuizDraft(user, run, { form, step }) {
  try {
    sessionStorage.setItem(draftKey(user, run), JSON.stringify({ form: toSaved(form), step }))
  } catch {
    // No storage: a reload starts the quiz over, as before.
  }
}

/** Forget it: the quiz was finished, skipped or cancelled. */
export function forgetQuizDraft(user, run) {
  try {
    sessionStorage.removeItem(draftKey(user, run))
  } catch {
    // Nothing kept, nothing to forget.
  }
}

// --- Saving -----------------------------------------------------------------------------------

/**
 * The profile without the entries a 422 named, so a retry can save the rest. The detail
 * is the backend's list of {path: [field, index], message} (an index names one pick, a
 * field alone the whole list); FastAPI's own {loc: ['body', field, index]} reads the
 * same. Anything that names nothing usable (a bare string, an empty path) clears the
 * profile: {} always saves.
 */
export function dropInvalid(profile, detail) {
  const saved = toSaved(profile)
  if (!Array.isArray(detail) || detail.length === 0) return {}
  const dropped = Object.fromEntries(PROFILE_FIELDS.map((field) => [field, new Set()]))
  const whole = new Set()
  for (const entry of detail) {
    const path = Array.isArray(entry?.path) ? entry.path : Array.isArray(entry?.loc) ? entry.loc.filter((p) => p !== 'body') : []
    const [field, index] = path
    if (!PROFILE_FIELDS.includes(field)) return {}
    if (Number.isInteger(index)) dropped[field].add(index)
    else whole.add(field)
  }
  const out = {}
  for (const [field, list] of Object.entries(saved)) {
    if (whole.has(field)) continue
    const kept = list.filter((_, i) => !dropped[field].has(i))
    if (kept.length) out[field] = kept
  }
  return out
}

/** Words for a failed load or save: never the backend's own text. */
export function friendlyError(err, doing = 'save your picks') {
  if (err?.status === 422) return `Some picks couldn't be saved. Take them out and try again.`
  if (err?.status === 429) return `That was quick. Wait a moment, then try again.`
  if (err?.status >= 500) return `Something went wrong on our side, so we couldn't ${doing}. Try again in a moment.`
  if (err?.status) return `We couldn't ${doing}. Try again in a moment.`
  return `We couldn't reach Yardbird to ${doing}. Check your connection and try again.`
}

// --- How Yardbird sees the user (GET /me/taste) ----------------------------------------------

/**
 * The written profile (TasteProfile.summary, backend persona.py) as the lines the page
 * shows: "Who: Grad students." -> {heading: 'Who', text: 'Grad students.'}. A line with
 * no short label before a colon is {heading: null, text}. Blank lines are skipped.
 */
export function summaryLines(summary) {
  return String(summary ?? '')
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = /^([^:]{1,40}):\s+(.+)$/.exec(line)
      // The newcomer's line is a sentence, not a label and a list.
      if (!match || line.startsWith('New to Yardbird')) return { heading: null, text: line }
      return { heading: match[1], text: match[2] }
    })
}

// The written profile is in the third person, for the assistant's model ("From their
// activity, leans toward …"); shown to the student as it is, it read as if it were about
// someone else. The page words each line to them instead, and keeps the exact text one
// tap away (TasteSummary). The backend's labels, persona.py _text, in the user's words.
const PERSONA_HEADINGS_FOR_YOU = {
  Who: 'You are',
  'Interested in': "You're into",
  Prefers: 'You prefer',
  'Organizers they like': 'Organizers you like',
  'Wants less of': 'You want less of',
  'From their activity, leans toward': 'From what you do, you lean toward',
  'Usually passes on': 'You usually pass on',
  Friends: 'Friends',
  Activity: 'Your activity',
}

const firstUp = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text)

// The model's asides inside a line (persona.py AGAINST_MORE, AGAINST_LESS), to the user.
const ASIDES_FOR_YOU = [
  [' (though they asked for more)', ' (though you asked for more)'],
  [' (though they asked for fewer)', ' (though you asked for fewer)'],
]
const asidesForYou = (text) => ASIDES_FOR_YOU.reduce((out, [them, you]) => out.split(them).join(you), text)

/**
 * The written profile's lines (summaryLines) worded to the user: each known label in the
 * second person, each text starting with a capital ("hearted, saved or turned down 49
 * events" under "Your activity"), the newcomer's sentence as "Nothing yet: …". A label
 * the page does not know yet is shown as the backend wrote it.
 */
export function personaLinesForYou(summary) {
  return summaryLines(summary).map((line) => {
    if (!line.heading) {
      if (line.text.startsWith('New to Yardbird')) {
        return { heading: null, text: "Nothing yet: you haven't picked any interests or reacted to any events." }
      }
      return { heading: null, text: firstUp(asidesForYou(line.text)) }
    }
    return { heading: PERSONA_HEADINGS_FOR_YOU[line.heading] ?? line.heading, text: firstUp(asidesForYou(line.text)) }
  })
}

/** Where a taste mostly comes from (TasteTerm.origin), in the page's words. */
export const ORIGIN_WORDS = { stated: 'From your profile', revealed: 'From what you did', crowd: 'From campus' }

const GROUP_WORDS = { timing: 'Time', format: 'Format', access: 'Access', perks: 'Perk', audience: 'Audience' }

/** What a taste term is, in a word: 'Organizer', 'Category', 'Type', 'Time', 'Topic'. */
export function termKindWord(term) {
  switch (term?.kind) {
    case 'source':
      return 'Organizer'
    case 'category':
      return 'Category'
    case 'subcategory':
      return 'Type'
    case 'tag':
      return GROUP_WORDS[tagGroup(term.tag)] ?? 'Tag'
    default:
      return 'Topic'
  }
}

// The general tags the pickers name in their own words: the bars say "Online" and
// "Evenings", as the quiz and the preferences do, not the taxonomy's "Virtual" and "Evening".
const OFFER_LABELS = Object.fromEntries([...TIMING, ...FORMAT, ...PERKS, ...HURDLES].map((tag) => [tag.slug, tag.label]))

/** A term's label for the page: a picker's word for a general tag it offers, else the
 *  backend's words, first letter up ('python' -> 'Python'). */
export const termLabel = (term) => {
  if (term?.kind === 'tag' && OFFER_LABELS[term.tag]) return OFFER_LABELS[term.tag]
  const label = String(term?.label || term?.tag || '')
  return label ? label[0].toUpperCase() + label.slice(1) : label
}
