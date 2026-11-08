// The profile: what the onboarding questionnaire asks (/welcome) and what the profile
// page lets the user change later (/profile). Its shape is contracts/profile.schema.json.
// Pure helpers and the fixed vocabulary the pickers offer; no React, no API.
//
// The choices come straight from the contracts, not from the backend: the taxonomy is
// the file the backend seeds its tags table from, and the targets are the sources the
// extractor reads. A questionnaire should offer the whole vocabulary, not only the tags
// that happen to be on this week's events, so there is no /tags call here. Slugs are
// permanent, so a saved profile never goes stale.
import taxonomy from '../../contracts/taxonomy.json'
import targets from '../../contracts/fixtures/targets.json'
import { prettySourceId } from './format.js'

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

/** The general tags by display group, in the taxonomy's order: [{slug, label, tags}]. */
export const TAG_GROUPS = Object.entries(taxonomy.groups)
  .map(([slug, label]) => ({
    slug,
    label,
    tags: taxonomy.general
      .filter((tag) => tag.group === slug)
      .map((tag) => ({ slug: tag.slug, label: tag.label, description: tag.description })),
  }))
  .filter((group) => group.tags.length > 0)

/** The schools and offices events come from, one per source_id, in the targets' order. */
export const SOURCES = [...new Set(targets.map((target) => target.source_id))].map((slug) => ({
  slug,
  label: prettySourceId(slug),
}))

// The schema's fields by kind, and its limits, so the form can refuse before the backend's 422.
export const PICK_FIELDS = ['categories', 'subcategories', 'tags', 'sources']
export const LIST_FIELDS = ['interests', 'avoid']
export const TEXT_FIELDS = ['about', 'looking_for', 'availability']
export const LIMITS = {
  categories: 10, subcategories: 20, tags: 20, sources: 20,
  interests: 10, avoid: 10, about: 300, looking_for: 300, availability: 200,
}
const ITEM_LENGTH = 60 // one interest or avoid entry

/** A profile with nothing in it: every list empty, every text blank. What the form edits. */
export function emptyProfile() {
  return {
    categories: [], subcategories: [], tags: [], sources: [],
    about: '', interests: [], looking_for: '', avoid: [], availability: '',
  }
}

/** The saved profile (possibly {}) -> the form's full shape. Unknown keys are dropped. */
export function fromSaved(saved) {
  const form = emptyProfile()
  for (const key of Object.keys(form)) {
    const value = saved?.[key]
    if (value == null) continue
    form[key] = Array.isArray(form[key]) ? [...value] : String(value)
  }
  return form
}

/** The form -> what PUT /me/profile gets: empty lists and blank text left out (the
 *  schema has no nulls), text trimmed. {} when nothing was filled in. */
export function toSaved(form) {
  const out = {}
  for (const key of [...PICK_FIELDS, ...LIST_FIELDS]) {
    if (form?.[key]?.length) out[key] = form[key]
  }
  for (const key of TEXT_FIELDS) {
    const text = String(form?.[key] ?? '').trim()
    if (text) out[key] = text
  }
  return out
}

/** Whether nothing has been picked or written. True for a skipped questionnaire. */
export const isEmptyProfile = (profile) => Object.keys(toSaved(profile)).length === 0

/** `list` with `slug` added or, if it was there, removed. */
export function toggle(list, slug) {
  return list.includes(slug) ? list.filter((s) => s !== slug) : [...list, slug]
}

/** Pick or unpick a category. Unpicking also drops its subcategories: the form only shows
 *  those under a picked category, so a hidden pick would be impossible to take back. */
export function toggleCategory(form, slug) {
  const categories = toggle(form.categories, slug)
  if (categories.includes(slug)) return { ...form, categories }
  const gone = new Set((CATEGORIES.find((c) => c.slug === slug)?.subcategories ?? []).map((s) => s.slug))
  return { ...form, categories, subcategories: form.subcategories.filter((s) => !gone.has(s)) }
}

/** Comma-separated text -> a list field's value: trimmed, blanks dropped, duplicates
 *  (ignoring case) dropped, each entry cut to the schema's length, the list capped. */
export function splitList(text, limit = 10) {
  const seen = new Set()
  const out = []
  for (const raw of String(text ?? '').split(/[,\n]/)) {
    const item = raw.trim().slice(0, ITEM_LENGTH)
    if (!item || seen.has(item.toLowerCase())) continue
    seen.add(item.toLowerCase())
    out.push(item)
    if (out.length === limit) break
  }
  return out
}

/** The list field as the text the input shows. */
export const joinList = (list) => (list ?? []).join(', ')
