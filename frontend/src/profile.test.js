// profile.js: the vocabulary the questionnaire offers, the form <-> saved-shape helpers,
// the More of / Less of exclusion and the 422 retry. Then the pieces that use them: the
// pickers (ProfileForm.jsx), the taste area (TasteSummary.jsx) and the quiz's Finish and
// Skip (pages/Onboarding.jsx), and the profile page's load order (pages/Profile.jsx),
// rendered into jsdom with the API and the session faked.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import taxonomy from '../../contracts/taxonomy.json'
import targets from '../../contracts/fixtures/targets.json'
import schema from '../../contracts/profile.schema.json'
import fixtures from '../../contracts/fixtures/profiles.json'
import {
  AGGREGATOR_SOURCES, AUDIENCE, CATEGORIES, FORMAT, HURDLES, LESS_FIELDS, LIMITS, MORE_FIELDS, PERKS, PROFILE_FIELDS, SOURCES, TAG_OFFERS, TIMING,
  audienceOf, dropInvalid, emptyProfile, fieldOf, friendlyError, fromSaved, isEmptyProfile, isFull, otherPicks, parentOf,
  forgetQuizDraft, loadQuizDraft, personaLinesForYou, pickCount, pickLabel, pickSide, sameProfile, saveQuizDraft, setAudience,
  setPick, subcategoryGroups, summaryLines, termKindWord, termLabel, toSaved, togglePick,
} from './profile.js'
import { ApiError } from './errors.js'
import api from './api.js'
import { PreferencesForm, QUIZ_STEPS } from './components/ProfileForm.jsx'
import TasteSummary from './components/TasteSummary.jsx'
import Onboarding from './pages/Onboarding.jsx'
import Profile, { sectionOf } from './pages/Profile.jsx'

// The session the quiz reads, and the two API calls it makes.
const auth = vi.hoisted(() => ({ session: { onboarded: false }, markOnboarded: () => {} }))
vi.mock('./AuthContext.jsx', () => ({ useAuth: () => auth }))
vi.mock('./api.js', () => ({
  default: { getMyProfile: vi.fn(), putMyProfile: vi.fn(), getMyTaste: vi.fn(), getNotifications: vi.fn() },
}))

const form = (picks = {}) => ({ ...emptyProfile(), ...picks })

describe('the vocabulary the pickers offer', () => {
  it('offers every category but the fallback, with its subcategories', () => {
    const slugs = CATEGORIES.map((c) => c.slug)
    expect(slugs).not.toContain('other')
    expect(slugs).toHaveLength(taxonomy.categories.length - 1)
    expect(CATEGORIES.find((c) => c.slug === 'career').subcategories.map((s) => s.slug)).toContain('career-fair')
    expect(CATEGORIES.every((c) => c.description)).toBe(true)
  })

  it('offers only real taxonomy general tags, each with a description', () => {
    const general = new Map(taxonomy.general.map((t) => [t.slug, t]))
    for (const tag of [...AUDIENCE, ...TIMING, ...FORMAT, ...PERKS, ...HURDLES]) {
      expect(general.has(tag.slug)).toBe(true)
      expect(tag.label).toBeTruthy()
      expect(tag.description).toBeTruthy()
    }
    expect(AUDIENCE.every((t) => general.get(t.slug).group === 'audience')).toBe(true)
    expect(TIMING.map((t) => t.slug)).toEqual(['morning', 'afternoon', 'evening', 'weekend'])
    expect(TIMING.every((t) => general.get(t.slug).group === 'timing')).toBe(true)
    // An event's shape is not a taste.
    expect([...TAG_OFFERS.more, ...TAG_OFFERS.less]).not.toContain('all-day')
    expect([...TAG_OFFERS.more, ...TAG_OFFERS.less]).not.toContain('multi-day')
    expect(TAG_OFFERS.less).toEqual(expect.arrayContaining(['registration-required', 'ticketed']))
  })

  it('lists each source once, with its short label', () => {
    expect(SOURCES.map((s) => s.slug)).toContain('harvard_seas')
    expect(new Set(SOURCES.map((s) => s.slug)).size).toBe(SOURCES.length)
    expect(SOURCES).toHaveLength(new Set(targets.map((t) => t.source_id)).size - AGGREGATOR_SOURCES.length)
    expect(SOURCES.find((s) => s.slug === 'harvard_seas').label).toBe('Harvard SEAS')
    expect(SOURCES.find((s) => s.slug === 'harvard_bkc').label).toBe('Berkman Klein Center')
  })

  it("leaves the Gazette out of the organizers: it lists everyone's events, and the ranking ignores a pick of it", () => {
    expect(AGGREGATOR_SOURCES).toEqual(['harvard_gazette'])
    expect(SOURCES.map((s) => s.slug)).not.toContain('harvard_gazette')
    // A profile saved before still shows it, among the picks the pickers do not offer, so it can be taken out.
    const form = { ...emptyProfile(), sources: ['harvard_gazette', 'harvard_seas'] }
    expect(otherPicks(form)).toEqual([{ kind: 'sources', side: 'more', slug: 'harvard_gazette', label: 'Harvard Gazette' }])
  })

  it('names any pick', () => {
    expect(pickLabel('categories', 'arts')).toBe('Arts & Culture')
    expect(pickLabel('subcategories', 'film-screening')).toBe('Film')
    expect(pickLabel('tags', 'open-to-public')).toBe('Open to the public')
    expect(pickLabel('sources', 'harvard_hks')).toBe('Harvard Kennedy School')
    expect(pickLabel('sources', 'career_center')).toBe('Career Center')
    expect(parentOf('career-fair')).toBe('career')
    expect(parentOf('nope')).toBeUndefined()
  })
})

describe('the schema', () => {
  it('reads every limit from the schema', () => {
    expect(PROFILE_FIELDS).toEqual(Object.keys(schema.properties))
    for (const field of PROFILE_FIELDS) expect(LIMITS[field]).toBe(schema.properties[field].maxItems)
    expect(LIMITS.subcategories).toBe(20)
    expect(LIMITS.less_categories).toBe(10)
    expect(LESS_FIELDS).toEqual(MORE_FIELDS.map((f) => `less_${f}`))
    expect(fieldOf('tags', 'less')).toBe('less_tags')
    expect(fieldOf('tags', 'more')).toBe('tags')
  })
})

describe('the form and the saved shape', () => {
  it('saves only what was picked, so a skipped questionnaire is {}', () => {
    expect(toSaved(emptyProfile())).toEqual({})
    expect(isEmptyProfile(emptyProfile())).toBe(true)
    expect(isEmptyProfile({})).toBe(true)
    const picked = form({ categories: ['arts'], less_tags: ['morning'] })
    expect(toSaved(picked)).toEqual({ categories: ['arts'], less_tags: ['morning'] })
    expect(isEmptyProfile(picked)).toBe(false)
    expect(pickCount(picked)).toBe(2)
  })

  it('loads a saved profile into the full form shape and drops v1 free text', () => {
    expect(fromSaved({})).toEqual(emptyProfile())
    expect(fromSaved(undefined)).toEqual(emptyProfile())
    const loaded = fromSaved({ tags: ['free'], less_sources: ['harvard_hbs'], about: 'Junior.', interests: ['jazz'] })
    expect(loaded.tags).toEqual(['free'])
    expect(loaded.less_sources).toEqual(['harvard_hbs'])
    expect(loaded).not.toHaveProperty('about')
    expect(loaded).not.toHaveProperty('interests')
    expect(Object.keys(loaded).sort()).toEqual([...PROFILE_FIELDS].sort())
  })

  it('round-trips every fixture profile', () => {
    for (const saved of fixtures) expect(toSaved(fromSaved(saved))).toEqual(saved)
  })

  it('compares profiles by their picks, in any order', () => {
    expect(sameProfile(form({ tags: ['a', 'b'] }), { tags: ['b', 'a'] })).toBe(true)
    expect(sameProfile({}, emptyProfile())).toBe(true)
    expect(sameProfile(form({ tags: ['a'] }), form({ less_tags: ['a'] }))).toBe(false)
    expect(sameProfile(form({ tags: ['a'] }), form({ tags: ['a', 'b'] }))).toBe(false)
  })
})

describe('More of and Less of never share a pick', () => {
  it('setPick moves a slug out of the twin list', () => {
    let f = setPick(form(), 'categories', 'career', 'more')
    expect(f.categories).toEqual(['career'])
    f = setPick(f, 'categories', 'career', 'less')
    expect(f.categories).toEqual([])
    expect(f.less_categories).toEqual(['career'])
    f = setPick(f, 'categories', 'career', null)
    expect(toSaved(f)).toEqual({})
  })

  it('works the same for every kind', () => {
    for (const [kind, slug] of [['subcategories', 'career-fair'], ['tags', 'morning'], ['sources', 'harvard_hbs']]) {
      const more = setPick(form(), kind, slug, 'more')
      const less = setPick(more, kind, slug, 'less')
      expect(less[kind]).toEqual([])
      expect(less[`less_${kind}`]).toEqual([slug])
      expect(pickSide(less, kind, slug)).toBe('less')
      expect(pickSide(more, kind, slug)).toBe('more')
      expect(pickSide(form(), kind, slug)).toBe(null)
    }
  })

  it('returns the same form when nothing changes', () => {
    const f = form({ tags: ['free'] })
    expect(setPick(f, 'tags', 'free', 'more')).toBe(f)
  })

  it('togglePick turns a chip on, then off, on its own side', () => {
    let f = togglePick(form(), 'tags', 'evening', 'more')
    expect(f.tags).toEqual(['evening'])
    f = togglePick(f, 'tags', 'evening', 'more')
    expect(f.tags).toEqual([])
    f = togglePick(form({ tags: ['evening'] }), 'tags', 'evening', 'less')
    expect(toSaved(f)).toEqual({ less_tags: ['evening'] })
  })

  it('a category leaving More of takes its More of subcategories, and only its own', () => {
    let f = form({ categories: ['arts', 'social'], subcategories: ['exhibition', 'games-trivia'], less_subcategories: ['tour'] })
    f = togglePick(f, 'categories', 'arts', 'more')
    expect(f.categories).toEqual(['social'])
    expect(f.subcategories).toEqual(['games-trivia'])
    expect(f.less_subcategories).toEqual(['tour']) // "skip tours" still means something
    expect(togglePick(f, 'categories', 'arts', 'more').categories).toEqual(['social', 'arts'])
  })

  it('refuses a pick into a full list', () => {
    const full = form({ subcategories: CATEGORIES.flatMap((c) => c.subcategories.map((s) => s.slug)).slice(0, LIMITS.subcategories) })
    expect(isFull(full, 'subcategories')).toBe(true)
    const spare = CATEGORIES.flatMap((c) => c.subcategories.map((s) => s.slug))[LIMITS.subcategories]
    expect(setPick(full, 'subcategories', spare, 'more')).toBe(full)
    // Out of a full list is always fine, and so is the other side.
    expect(setPick(full, 'subcategories', full.subcategories[0], null).subcategories).toHaveLength(LIMITS.subcategories - 1)
    expect(setPick(full, 'subcategories', spare, 'less').less_subcategories).toEqual([spare])
  })
})

describe('I\'m a…', () => {
  it('is a single choice among the audience tags, beside the other tags', () => {
    let f = setAudience(form({ tags: ['evening'] }), 'grad-students')
    expect(f.tags).toEqual(['evening', 'grad-students'])
    expect(audienceOf(f)).toBe('grad-students')
    f = setAudience(f, 'undergrads')
    expect(f.tags).toEqual(['evening', 'undergrads'])
    f = setAudience(f, null)
    expect(f.tags).toEqual(['evening'])
    expect(audienceOf(f)).toBe(null)
  })

  it('tidies a profile saved with two answers', () => {
    const f = setAudience(form({ tags: ['alumni', 'undergrads', 'free'] }), 'grad-students')
    expect(f.tags).toEqual(['free', 'grad-students'])
  })

  it('takes the answer out of Less of', () => {
    const f = setAudience(form({ less_tags: ['undergrads'] }), 'undergrads')
    expect(toSaved(f)).toEqual({ tags: ['undergrads'] })
  })
})

describe('what the form shows', () => {
  it('shows a subcategory group under each picked category, and under any with a pick of its own', () => {
    const f = form({ categories: ['social', 'arts'], subcategories: ['lecture'], less_subcategories: ['career-fair'] })
    expect(subcategoryGroups(f, 'more').map((c) => c.slug)).toEqual(['academic', 'social', 'arts'])
    expect(subcategoryGroups(f, 'less').map((c) => c.slug)).toEqual(['career', 'social', 'arts'])
    expect(subcategoryGroups(form(), 'more')).toEqual([])
  })

  it('lists the picks no picker offers, so they can still be taken out', () => {
    const f = fromSaved(fixtures[2]) // its Less of tags hold an audience tag, which no Less of picker offers
    const others = otherPicks(f)
    expect(others).toContainEqual({ kind: 'tags', side: 'less', slug: 'undergrads', label: 'Undergrads' })
    const g = form({ categories: ['other'], tags: ['open-to-public', 'evening'], sources: ['career_center', 'harvard_seas'] })
    expect(otherPicks(g)).toEqual([
      { kind: 'categories', side: 'more', slug: 'other', label: 'Other' },
      { kind: 'tags', side: 'more', slug: 'open-to-public', label: 'Open to the public' },
      { kind: 'sources', side: 'more', slug: 'career_center', label: 'Career Center' },
    ])
    expect(otherPicks(form({ tags: ['evening', 'undergrads'], less_tags: ['ticketed'] }))).toEqual([])
  })
})

describe('saving after a 422', () => {
  it('drops exactly the entries the 422 names', () => {
    const profile = form({ categories: ['arts', 'career'], tags: ['free'], less_categories: ['career'] })
    const detail = [
      { path: ['less_categories', 0], message: "'career' is in both categories and less_categories" },
      { path: ['tags'], message: 'is too long' },
    ]
    expect(dropInvalid(profile, detail)).toEqual({ categories: ['arts', 'career'] })
  })

  it('reads FastAPI\'s {loc} entries too', () => {
    const profile = form({ sources: ['a', 'b'] })
    expect(dropInvalid(profile, [{ loc: ['body', 'sources', 1], msg: 'bad' }])).toEqual({ sources: ['a'] })
  })

  it('falls back to {} when the detail names nothing usable', () => {
    const profile = form({ categories: ['arts'] })
    expect(dropInvalid(profile, 'Profile must be an object')).toEqual({})
    expect(dropInvalid(profile, [{ path: [], message: 'x' }])).toEqual({})
    expect(dropInvalid(profile, [{ path: ['about'], message: 'is not a profile field' }])).toEqual({})
    expect(dropInvalid(profile, [])).toEqual({})
  })

  it('never shows the backend\'s words', () => {
    const raw = "'career' is in both categories and less_categories"
    for (const err of [{ status: 422, message: raw }, { status: 500 }, { status: 404 }, new TypeError('Failed to fetch')]) {
      const text = friendlyError(err)
      expect(text).not.toContain(raw)
      expect(text.length).toBeGreaterThan(10)
    }
    expect(friendlyError(new TypeError('Failed to fetch'))).toMatch(/connection/)
    expect(friendlyError({ status: 503 }, 'load your profile')).toMatch(/load your profile/)
  })
})

describe('the taste helpers', () => {
  it('splits the written profile into labelled lines', () => {
    const summary = 'Who: Grad students.\nInterested in: Arts & Culture, especially Film.\n\nNo label here\n'
    expect(summaryLines(summary)).toEqual([
      { heading: 'Who', text: 'Grad students.' },
      { heading: 'Interested in', text: 'Arts & Culture, especially Film.' },
      { heading: null, text: 'No label here' },
    ])
    expect(summaryLines('New to Yardbird: no stated or learned preferences yet.')).toEqual([
      { heading: null, text: 'New to Yardbird: no stated or learned preferences yet.' },
    ])
    expect(summaryLines('')).toEqual([])
    expect(summaryLines(null)).toEqual([])
  })

  it('words the written profile to the user, keeping labels it does not know', () => {
    const summary = [
      'Who: a grad student.',
      'From their activity, leans toward: events about finance, Harvard Art Museums events.',
      'Usually passes on: academic events (though they asked for more), talks.',
      'Activity: hearted, saved or turned down 49 events in the last 6 weeks; 1 upcoming event saved.',
      'Mood: curious.',
    ].join('\n')
    expect(personaLinesForYou(summary)).toEqual([
      { heading: 'You are', text: 'A grad student.' },
      { heading: 'From what you do, you lean toward', text: 'Events about finance, Harvard Art Museums events.' },
      { heading: 'You usually pass on', text: 'Academic events (though you asked for more), talks.' },
      { heading: 'Your activity', text: 'Hearted, saved or turned down 49 events in the last 6 weeks; 1 upcoming event saved.' },
      { heading: 'Mood', text: 'Curious.' },
    ])
    expect(personaLinesForYou("New to Yardbird: hasn't picked any interests or reacted to any events yet.")).toEqual([
      { heading: null, text: "Nothing yet: you haven't picked any interests or reacted to any events." },
    ])
  })

  it('keeps the quiz draft per account and run, and forgets it', () => {
    sessionStorage.clear()
    const picks = form({ categories: ['arts'], tags: ['grad-students'] })
    saveQuizDraft('Maya@College.edu', 'first', { form: picks, step: 2 })
    expect(loadQuizDraft('maya@college.edu', 'first')).toEqual({ form: picks, step: 2 })
    expect(loadQuizDraft('maya@college.edu', 'redo')).toBeNull()
    expect(loadQuizDraft('theo@college.edu', 'first')).toBeNull()
    forgetQuizDraft('maya@college.edu', 'first')
    expect(loadQuizDraft('maya@college.edu', 'first')).toBeNull()
    sessionStorage.setItem('yardbird.quiz.first.maya@college.edu', '{not json')
    expect(loadQuizDraft('maya@college.edu', 'first')).toBeNull()
  })

  it('names what a term is, and capitalizes a keyword', () => {
    expect(termKindWord({ tag: 'source:harvard_seas', kind: 'source' })).toBe('Organizer')
    expect(termKindWord({ tag: 'arts', kind: 'category' })).toBe('Category')
    expect(termKindWord({ tag: 'film-screening', kind: 'subcategory' })).toBe('Type')
    expect(termKindWord({ tag: 'evening', kind: 'tag' })).toBe('Time')
    expect(termKindWord({ tag: 'free', kind: 'tag' })).toBe('Access')
    expect(termKindWord({ tag: 'python', kind: 'keyword' })).toBe('Topic')
    expect(termLabel({ tag: 'python', label: 'python' })).toBe('Python')
    // A general tag the pickers offer reads in the pickers' words.
    expect(termLabel({ tag: 'virtual', kind: 'tag', label: 'Virtual' })).toBe('Online')
    expect(termLabel({ tag: 'evening', kind: 'tag', label: 'Evening' })).toBe('Evenings')
    expect(termLabel({ tag: 'grad-students', kind: 'tag', label: 'Grad students' })).toBe('Grad students')
  })
})

// --- Rendered ----------------------------------------------------------------------------

globalThis.IS_REACT_ACT_ENVIRONMENT = true
const mounted = []

async function render(element) {
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container)
  await act(async () => root.render(element))
  mounted.push({ root, container })
  return container
}

afterEach(async () => {
  while (mounted.length) {
    const { root, container } = mounted.pop()
    await act(async () => root.unmount())
    container.remove()
  }
})

const click = (el) => act(async () => el.click())
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 0)))
const text = (el) => el.textContent.replace(/\s+/g, ' ').trim()
/** The buttons inside `scope` whose text starts with `name`. */
const buttons = (scope, name) => [...scope.querySelectorAll('button')].filter((b) => text(b).startsWith(name))
const group = (scope, label) => scope.querySelector(`[aria-label="${label}"]`)

/** The preferences form over its own state; `latest` sees every update. */
function Harness({ initial, latest }) {
  const [state, setState] = useState(initial)
  latest.form = state
  return h(PreferencesForm, { form: state, setForm: setState })
}

describe('the pickers', () => {
  it('a More of pick shows disabled in Less of, captioned, and moving it back is one tap away', async () => {
    const latest = {}
    const view = await render(h(Harness, { initial: form(), latest }))
    const career = () => buttons(group(view, 'More of: kinds of events'), 'Career')[0]
    const lessCareer = () => buttons(group(view, 'Less of: kinds of events'), 'Career')[0]
    await click(career())
    expect(career().getAttribute('aria-pressed')).toBe('true')
    expect(lessCareer().disabled).toBe(true)
    expect(text(lessCareer())).toContain('In your More of list')
    // Its subcategories open under More of, and "Within Career, skip…" under Less of.
    expect(text(view)).toContain('Within Career, skip…')
    const fair = () => buttons(group(view, 'Career: more specific'), 'Career fair')[0]
    await click(fair())
    const lessFair = buttons(group(view, 'Within Career, skip'), 'Career fair')[0]
    expect(lessFair.disabled).toBe(true)
    expect(text(lessFair)).toContain('In your More of list')
    expect(toSaved(latest.form)).toEqual({ categories: ['career'], subcategories: ['career-fair'] })
    // Taking Career out of More of frees its Less of chip.
    await click(career())
    expect(lessCareer().disabled).toBe(false)
    await click(lessCareer())
    expect(toSaved(latest.form)).toEqual({ less_categories: ['career'] })
    expect(text(career())).toContain('In your Less of list')
  })

  it('says "20 of 20" at the cap and refuses another pick', async () => {
    const twenty = CATEGORIES.flatMap((c) => c.subcategories.map((s) => s.slug)).slice(0, LIMITS.subcategories)
    const latest = {}
    const view = await render(h(Harness, { initial: form({ categories: ['career', 'academic', 'social'], subcategories: twenty }), latest }))
    expect(text(view)).toContain('20 of 20 specific picks, the most there can be')
    expect(text(group(view, 'Social: more specific'))).toContain("That's the limit for this list.")
    expect(text(group(view, 'Career: more specific'))).not.toContain("That's the limit") // nothing left to refuse there
    const off = buttons(group(view, 'Social: more specific'), '').filter((b) => b.getAttribute('aria-pressed') === 'false')
    expect(off.length).toBeGreaterThan(0)
    expect(off.every((b) => b.disabled)).toBe(true)
    const on = buttons(group(view, 'Career: more specific'), 'Career fair')[0]
    expect(on.disabled).toBe(false)
    await click(on)
    expect(latest.form.subcategories).toHaveLength(19)
    expect(text(view)).toContain('19 of 20')
  })

  it('"I\'m a…" is a radio group: one answer, arrow keys move it, a second tap clears it', async () => {
    const latest = {}
    const view = await render(h(Harness, { initial: form({ tags: ['evening'] }), latest }))
    // The audience's radios (the phone's More of | Less of switches are radio groups too).
    const radios = [...view.querySelectorAll('.prof-audience [role="radio"]')]
    expect(radios.map(text)).toEqual(AUDIENCE.map((a) => a.label))
    await click(radios[1])
    expect(audienceOf(latest.form)).toBe('grad-students')
    expect(radios[1].getAttribute('aria-checked')).toBe('true')
    await act(async () => radios[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(audienceOf(latest.form)).toBe('faculty-staff')
    expect(document.activeElement).toBe(radios[2])
    await click(radios[2])
    expect(audienceOf(latest.form)).toBe(null)
    expect(latest.form.tags).toEqual(['evening'])
  })

  it('lists picks no question asks about, and takes them out', async () => {
    const latest = {}
    const view = await render(h(Harness, { initial: form({ tags: ['open-to-public'], less_tags: ['undergrads'] }), latest }))
    expect(text(view)).toContain('Also in your profile')
    const remove = view.querySelector('[aria-label="Take Open to the public out of your More of list"]')
    await click(remove)
    expect(toSaved(latest.form)).toEqual({ less_tags: ['undergrads'] })
  })

  it('a narrow screen switches between More of and Less of, each counting its picks', async () => {
    const latest = {}
    const view = await render(h(Harness, { initial: form({ categories: ['arts'], subcategories: ['film-screening'], less_sources: ['harvard_ilab'] }), latest }))
    const switches = [...view.querySelectorAll('.prof-twin-switch')]
    expect(switches.map((s) => s.getAttribute('aria-label'))).toEqual([
      'Kinds of events: which list', 'When and how: which list', 'Organizers: which list',
    ])
    expect([...switches[0].querySelectorAll('[role="radio"]')].map(text)).toEqual(['More of · 2', 'Less of'])
    const organizers = switches[2]
    expect([...organizers.querySelectorAll('[role="radio"]')].map(text)).toEqual(['More of', 'Less of · 1'])
    const twin = organizers.closest('.prof-twin')
    expect(twin.dataset.side).toBe('more')
    await click(organizers.querySelectorAll('[role="radio"]')[1])
    expect(twin.dataset.side).toBe('less')
    // Both lists stay mounted, so the taken state still reads across them.
    await click(buttons(group(view, 'More of: kinds of events'), 'Career')[0])
    expect([...switches[0].querySelectorAll('[role="radio"]')].map(text)).toEqual(['More of · 3', 'Less of'])
  })

  it('asks two short questions, each with a title and a hint', () => {
    expect(QUIZ_STEPS.map((s) => s.title)).toEqual(['What are you into?', 'When do you like to go?'])
    expect(QUIZ_STEPS[0].hint).toBe('Tap any that fit. You can fine-tune later.')
  })
})

describe('the taste area', () => {
  const taste = {
    summary: 'Who: Grad students.\nFrom their activity, leans toward: Harvard SEAS events.',
    personalized: true,
    likes: [{ tag: 'source:harvard_seas', kind: 'source', label: 'Harvard SEAS', taste: 0.8, strength: 3, origin: 'revealed' }],
    passes: [{ tag: 'career-fair', kind: 'subcategory', label: 'Career fair', taste: -0.4, strength: 2, origin: 'stated' }],
    crowd: [{ tag: 'free', kind: 'tag', label: 'Free', taste: 0.5, strength: 3, origin: 'crowd' }],
    stated: {},
    activity: { decisions: 3, saved: 1 },
    as_of: '2026-11-18T12:00:00-05:00',
  }

  async function renderTaste(props) {
    const router = createMemoryRouter([{ path: '/', element: h(TasteSummary, props) }])
    return render(h(RouterProvider, { router }))
  }

  it('shows the written profile line by line, and each taste in words', async () => {
    const view = await renderTaste({ taste })
    const terms = [...view.querySelectorAll('.prof-persona dt')].map(text)
    expect(terms).toEqual(['You are', 'From what you do, you lean toward'])
    expect(text(view)).toContain("What Yardbird's assistant knows about you")
    // The exact text the model reads stays one tap away, word for word.
    expect(view.querySelector('.prof-persona-raw p').textContent).toBe(taste.summary)
    const rows = [...view.querySelectorAll('.prof-bar-row')].map(text)
    expect(rows[0]).toContain('Harvard SEAS')
    expect(rows[0]).toContain('From what you did')
    expect(rows[0]).toContain('pulls your feed up (strong)')
    expect(rows[1]).toContain('From your profile')
    expect(rows[1]).toContain('holds your feed back (medium)')
    expect(text(view)).toContain('Popular on campus')
    expect(text(view)).not.toContain('0.8') // the numbers are for drawing only
  })

  it('says what to do when there is nothing to show yet', async () => {
    const empty = { ...taste, personalized: false, summary: 'New to Yardbird: no stated or learned preferences yet.', likes: [], passes: [], crowd: [] }
    const view = await renderTaste({ taste: empty })
    expect(text(view)).toContain('Swipe a few cards on Discover and this fills in.')
    expect(text(view)).toContain('Nothing stands out on campus yet.')
    expect(text(view)).toContain('Answer a few questions under Your preferences')
  })

  it('still says what to do when a glance at Discover already made the feed personal', async () => {
    const glanced = { ...taste, personalized: true, summary: 'New to Yardbird: no stated or learned preferences yet.', likes: [], passes: [], stated: {} }
    const view = await renderTaste({ taste: glanced })
    expect(text(view)).toContain('Answer a few questions under Your preferences')
    // ...and not once there is something of their own to show.
    const view2 = await renderTaste({ taste })
    expect(text(view2)).not.toContain('Answer a few questions')
  })

  it('offers a retry when it could not load', async () => {
    const onRetry = vi.fn()
    const view = await renderTaste({ taste: null, error: new ApiError(500, 'boom'), onRetry })
    expect(text(view)).not.toContain('boom')
    await click(buttons(view, 'Try again')[0])
    expect(onRetry).toHaveBeenCalled()
  })
})

describe('the quiz: Finish and Skip', () => {
  let router

  beforeEach(() => {
    window.scrollTo = vi.fn() // jsdom has none; each new step scrolls to the top
    sessionStorage.clear() // the quiz keeps its draft there
    auth.session = { onboarded: false, email: 'new@college.edu' }
    auth.markOnboarded = vi.fn()
    api.putMyProfile.mockReset()
    api.getMyProfile.mockReset()
  })

  async function open(state) {
    router = createMemoryRouter(
      [
        { path: '/welcome', element: h(Onboarding) },
        { path: '/', element: h('p', null, 'Discover') },
        { path: '/profile', element: h('p', null, 'Profile page') },
      ],
      { initialEntries: [{ pathname: '/welcome', state }] },
    )
    const view = await render(h(RouterProvider, { router }))
    await settle()
    return view
  }

  it('is taps only: no text box, and a picked kind opens no further choices', async () => {
    const view = await open()
    for (let i = 0; i < QUIZ_STEPS.length; i++) {
      expect(view.querySelectorAll('input, textarea, [contenteditable]')).toHaveLength(0)
      if (i === 0) {
        await click(buttons(view, 'Arts & Culture')[0])
        expect(buttons(view, 'Arts & Culture')[0].getAttribute('aria-pressed')).toBe('true')
        // Its subcategories (Film, Music…) are /profile's, not the quiz's.
        expect(view.querySelector('.prof-subgroups')).toBeNull()
        expect(text(view)).not.toContain('Less of')
      }
      if (i < QUIZ_STEPS.length - 1) await click(buttons(view, 'Next')[0])
    }
    expect(text(view)).toContain('on your profile any time')
  })

  it('every step keeps a button named Skip…', async () => {
    const view = await open()
    for (let i = 0; i < QUIZ_STEPS.length; i++) {
      expect(text(view.querySelector('h1'))).toBe(QUIZ_STEPS[i].title)
      expect(buttons(view, 'Skip').length).toBe(1)
      if (i < QUIZ_STEPS.length - 1) await click(buttons(view, 'Next')[0])
    }
  })

  it('Skip saves the picks so far and goes to Discover', async () => {
    api.putMyProfile.mockResolvedValue({})
    const view = await open()
    await click(buttons(view, 'Arts & Culture')[0])
    expect(text(buttons(view, 'Skip')[0])).toBe('Skip the rest')
    await click(buttons(view, 'Skip')[0])
    await settle()
    expect(api.putMyProfile).toHaveBeenCalledWith({ categories: ['arts'] })
    expect(auth.markOnboarded).toHaveBeenCalled()
    expect(router.state.location.pathname).toBe('/')
  })

  it('Skip retries once without what a 422 named', async () => {
    api.putMyProfile
      .mockRejectedValueOnce(new ApiError(422, [{ path: ['categories', 0], message: "'arts' is not a category slug" }]))
      .mockResolvedValueOnce({})
    const view = await open()
    await click(buttons(view, 'Arts & Culture')[0])
    await click(buttons(view, 'Career')[0])
    await click(buttons(view, 'Skip')[0])
    await settle()
    expect(api.putMyProfile).toHaveBeenCalledTimes(2)
    expect(api.putMyProfile.mock.calls[1][0]).toEqual({ categories: ['career'] })
    expect(router.state.location.pathname).toBe('/')
  })

  it('Skip never strands anyone, even when nothing saves', async () => {
    api.putMyProfile.mockRejectedValue(new TypeError('Failed to fetch'))
    const view = await open()
    await click(buttons(view, 'Skip')[0])
    await settle()
    expect(router.state.location.pathname).toBe('/')
    expect(auth.markOnboarded).toHaveBeenCalled()
  })

  it('Finish that cannot save stays, with friendly words', async () => {
    api.putMyProfile.mockRejectedValue(new TypeError('Failed to fetch'))
    const view = await open()
    await click(buttons(view, 'Arts & Culture')[0])
    for (let i = 0; i < QUIZ_STEPS.length - 1; i++) await click(buttons(view, 'Next')[0])
    await click(buttons(view, "Show me what's on")[0])
    await settle()
    expect(router.state.location.pathname).toBe('/welcome')
    expect(text(view.querySelector('[role="alert"]'))).toMatch(/connection/)
    expect(auth.markOnboarded).not.toHaveBeenCalled()
  })

  it('keeps the answers and the step across a reload, and forgets them once finished', async () => {
    api.putMyProfile.mockResolvedValue({})
    let view = await open()
    await click(buttons(view, 'Arts & Culture')[0])
    await click(buttons(view, 'Next')[0])
    // The tab reloads: a new mount of the quiz.
    const { root, container } = mounted.pop()
    await act(async () => root.unmount())
    container.remove()
    view = await open()
    expect(text(view.querySelector('h1'))).toBe(QUIZ_STEPS[1].title)
    for (let i = 1; i < QUIZ_STEPS.length - 1; i++) await click(buttons(view, 'Next')[0])
    await click(buttons(view, "Show me what's on")[0])
    await settle()
    expect(api.putMyProfile).toHaveBeenCalledWith({ categories: ['arts'] })
    expect(loadQuizDraft('new@college.edu', 'first')).toBeNull()
    // The visit that finished the quiz keeps the daily pop-up to its pill.
    expect(sessionStorage.getItem('yardbird.picks.firstvisit.new@college.edu')).toBeTruthy()
  })

  it('says what finishing with nothing picked means before saving it', async () => {
    api.putMyProfile.mockResolvedValue({})
    const view = await open()
    for (let i = 0; i < QUIZ_STEPS.length - 1; i++) await click(buttons(view, 'Next')[0])
    expect(text(view)).toContain("Nothing picked yet: your feed will start with what's popular on campus.")
    expect(buttons(view, "Show me what's on")).toHaveLength(0)
    await click(buttons(view, "See what's popular")[0])
    await settle()
    expect(api.putMyProfile).toHaveBeenCalledWith({})
    expect(router.state.location.pathname).toBe('/')
  })

  it('retaken from /profile, it starts from the saved answers and goes back there', async () => {
    auth.session = { onboarded: true }
    api.getMyProfile.mockResolvedValue({ categories: ['arts'], less_tags: ['ticketed'] })
    api.putMyProfile.mockResolvedValue({})
    const view = await open({ from: '/profile' })
    expect(text(view)).toContain('Retake the quiz')
    expect(buttons(view, 'Arts & Culture')[0].getAttribute('aria-pressed')).toBe('true')
    for (let i = 0; i < QUIZ_STEPS.length - 1; i++) await click(buttons(view, 'Next')[0])
    await click(buttons(view, 'Save my answers')[0])
    await settle()
    expect(api.putMyProfile).toHaveBeenCalledWith({ categories: ['arts'], less_tags: ['ticketed'] })
    expect(router.state.location.pathname).toBe('/profile')
  })

  it('retaken, Cancel goes back to /profile and saves nothing', async () => {
    auth.session = { onboarded: true }
    api.getMyProfile.mockResolvedValue({ categories: ['arts'] })
    const view = await open({ from: '/profile' })
    expect(buttons(view, 'Skip')).toHaveLength(0)
    await click(buttons(view, 'Academic')[0]) // an edit, then a change of mind
    await click(buttons(view, 'Cancel')[0])
    await settle()
    expect(api.putMyProfile).not.toHaveBeenCalled()
    expect(router.state.location.pathname).toBe('/profile')
  })
})

describe('the profile page', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    auth.session = { onboarded: true, username: 'maya', email: 'maya@college.edu' }
    api.getMyProfile.mockReset()
    api.getMyTaste.mockReset()
    api.getMyProfile.mockResolvedValue({ categories: ['arts'] })
    api.getNotifications.mockResolvedValue({
      email: 'maya@college.edu', email_digest: false, email_available: true,
      whatsapp: { available: false, linked: false, number: null, reminders: false, linked_at: null, business_number: null },
    })
  })
  afterEach(() => vi.useRealTimers())

  const flush = (ms = 0) => act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
  async function open(path = '/profile') {
    const router = createMemoryRouter([{ path: '/profile', element: h(Profile) }], { initialEntries: [path] })
    const view = await render(h(RouterProvider, { router }))
    await flush()
    view.router = router
    return view
  }

  it('holds the preferences until the taste area above has loaded, so they never jump down', async () => {
    api.getMyTaste.mockReturnValue(new Promise(() => {})) // still loading
    const view = await open()
    expect(view.querySelector('#preferences')).toBeNull()
    expect(view.querySelector('#account-title')).toBeNull()
    await flush(1500) // a slow taste holds them back no longer than this
    expect(view.querySelector('#preferences')).not.toBeNull()
    expect(buttons(view, 'Arts & Culture')[0].getAttribute('aria-pressed')).toBe('true')
  })

  it('shows them at once when the taste area could not load', async () => {
    api.getMyTaste.mockRejectedValue(new TypeError('Failed to fetch'))
    const view = await open()
    expect(view.querySelector('#preferences')).not.toBeNull()
    expect(view.querySelector('#account-title')).not.toBeNull()
  })

  it('shows the notifications between the preferences and the account', async () => {
    api.getMyTaste.mockRejectedValue(new TypeError('Failed to fetch'))
    const view = await open()
    const order = [...view.querySelectorAll('#preferences, #notifications, #account-title')].map((el) => el.id)
    expect(order).toEqual(['preferences', 'notifications', 'account-title'])
  })

  it('shows one section at a time, named by the hash, with a menu to the others', async () => {
    api.getMyTaste.mockRejectedValue(new TypeError('Failed to fetch'))
    const view = await open()
    const tabs = [...view.querySelectorAll('.prof-tabs a')]
    expect(tabs.map(text)).toEqual(['Your taste', 'Preferences', 'Notifications', 'Account'])
    expect(tabs[0].getAttribute('aria-current')).toBe('page')
    // Your taste is open; the others stay mounted (unsaved edits survive a switch) but hidden.
    expect(view.querySelector('#preferences').hidden).toBe(true)
    expect(view.querySelector('#notifications').closest('[hidden]')).not.toBeNull()
    await click(tabs[1])
    expect(view.router.state.location.hash).toBe('#preferences')
    expect(view.querySelector('#preferences').hidden).toBe(false)
    expect(view.querySelector('.prof-tabs a[aria-current="page"]').textContent).toBe('Preferences')
  })

  it('opens the section the address names, as the email\'s "Email settings" link does, without waiting for the taste', async () => {
    api.getMyTaste.mockReturnValue(new Promise(() => {})) // still loading
    const view = await open('/profile#notifications')
    expect(view.querySelector('#notifications').closest('[hidden]')).toBeNull()
    expect(view.querySelector('#preferences').hidden).toBe(true)
    expect(sectionOf('#account')).toBe('account')
    expect(sectionOf('#nonsense')).toBe('taste')
    expect(sectionOf('')).toBe('taste')
  })

  it('marks Preferences in the menu while it has unsaved changes', async () => {
    api.getMyTaste.mockRejectedValue(new TypeError('Failed to fetch'))
    const view = await open('/profile#preferences')
    expect(view.querySelector('.prof-tab-dot')).toBeNull()
    await click(buttons(view, 'Social')[0])
    expect(view.querySelector('.prof-tab-dot')).not.toBeNull()
  })
})
