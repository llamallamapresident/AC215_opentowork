// chat.js: what a Chat turn sends, how an answer's plan becomes chips and what removing
// one sends, the line under them, friends' and popularity chips, how a card names its
// channel and category, layouts, the More rows, decisions from the
// event bus, friendly errors, and the conversation kept in sessionStorage.
import { afterEach, describe, expect, it } from 'vitest'
import {
  NO_MODEL_BANNER,
  SUGGESTIONS,
  VIA_HINTS,
  VIA_LABELS,
  POPULAR_MIN_GOING,
  answerLayout,
  answerNote,
  answerText,
  applyToEntries,
  cardCategories,
  chatErrorText,
  chipRequest,
  conversationEvents,
  historyFor,
  lastPlan,
  loadConversation,
  loadingText,
  moreSections,
  moreTitles,
  pickLayout,
  pickWhy,
  planChips,
  questionRequest,
  saveConversation,
  shownIds,
  storageKey,
  viaChip,
  whenLabel,
  withoutChip,
  withoutHeading,
} from './chat.js'
import { ApiError } from './errors.js'

const event = (id, extra = {}) => ({ id, title: `Event ${id}`, rsvp_status: 'none', liked: false, ...extra })
const pick = (id, via = 'taste', why = `Why ${id}`) => ({ event: event(id), why, via })

/** An AskPlan as the backend returns it (validated, with the server-set fields). */
const plan = (extra = {}) => ({
  intent: 'find_events', search_text: '', when: 'any', date_from: null, date_to: null, time_of_day: 'any',
  categories: [], subcategories: [], tags: [], sources: [], only_saved: false, use_taste: true, want: 4, refers_to: [],
  start_after: '2026-11-18T05:00:00+00:00', start_before: '2027-01-17T05:00:00+00:00', relaxed: [],
  ...extra,
})

const result = (extra = {}) => ({
  status: 'answered', answer: 'Here are a few.', picks: [pick(1), pick(2, 'question')], more: { taste: [], question: [] },
  events: [], plan: plan(), follow_ups: [], candidates: { taste: 1, question: 1 }, ...extra,
})

const user = (text, id = `u-${text}`) => ({ id, role: 'user', text })
const answer = (res, extra = {}) => ({ id: `a-${Math.random()}`, role: 'assistant', question: 'q', history: [], result: res, ...extra })

describe('words', () => {
  it('offers the five starting questions and names every channel', () => {
    expect(SUGGESTIONS).toEqual([
      "What's on this weekend?", 'Free food today', 'AI or data science talks this week', 'Something fun tonight',
      'Career events for grad students',
    ])
    expect(VIA_LABELS).toEqual({ taste: 'For you', question: 'Matches your question', both: 'For you & your question', shown: 'From your last answer' })
    expect(Object.keys(VIA_HINTS)).toEqual(Object.keys(VIA_LABELS))
    expect(NO_MODEL_BANNER).toBe('AI is offline — closest matches by keywords and your taste')
  })

  it('says something for every status, preferring the backend’s own words', () => {
    expect(answerText(result())).toBe('Here are a few.')
    expect(answerText(result({ answer: '' }))).toBe("Here's what I found.")
    expect(answerText(result({ status: 'nothing_fits', answer: 'I couldn’t find “jazz” this weekend.', picks: [] }))).toBe('I couldn’t find “jazz” this weekend.')
    expect(answerText(result({ status: 'nothing_fits', answer: '', picks: [] }))).toMatch(/couldn't find anything/)
    expect(answerText(result({ status: 'off_topic', answer: '', picks: [] }))).toMatch(/^I can only help you find/)
    // no_model writes no words of its own: the banner says it, unless nothing matched at all.
    expect(answerText(result({ status: 'no_model', answer: '' }))).toBe('')
    expect(answerText(result({ status: 'no_model', answer: '', picks: [] }))).toMatch(/^Nothing matched your words/)
  })

  it('stages the loading line as the wait grows', () => {
    expect(loadingText(0)).toBe('Reading your question…')
    expect(loadingText(1500)).toBe('Looking through upcoming events…')
    expect(loadingText(4000)).toBe('Choosing the best fits…')
    expect(loadingText(20000)).toBe('Still working on it…')
  })

  it('turns failures into words the user can act on, never the raw detail', () => {
    expect(chatErrorText(new ApiError(429, 'raw backend text'))).toBe("You're asking quickly — try again in a minute.")
    expect(chatErrorText(new ApiError(422, [{ loc: ['body', 'question'], msg: 'x' }]))).toMatch(/rephrasing/)
    expect(chatErrorText(new TypeError('Failed to fetch'))).toBe("Couldn't reach Yardbird. Try again in a moment.")
    // Only a browser that knows it is offline is told to check the connection.
    const online = Object.getOwnPropertyDescriptor(Navigator.prototype, 'onLine')
    Object.defineProperty(navigator, 'onLine', { configurable: true, get: () => false })
    try {
      expect(chatErrorText(new TypeError('Failed to fetch'))).toMatch(/offline/)
    } finally {
      delete navigator.onLine
      if (online) Object.defineProperty(Navigator.prototype, 'onLine', online)
    }
    expect(chatErrorText(new ApiError(500, 'boom'))).not.toContain('boom')
  })
})

describe('what a turn sends', () => {
  it('sends the last three exchanges, oldest first, each answer with the ids it showed', () => {
    const entries = []
    for (let i = 1; i <= 4; i += 1) {
      entries.push(user(`question ${i}`))
      entries.push(answer(result({ answer: `answer ${i}`, picks: [pick(i * 10), pick(i * 10 + 1)] })))
    }
    const history = historyFor(entries)
    expect(history).toHaveLength(6)
    expect(history[0]).toEqual({ role: 'user', text: 'question 2' })
    expect(history[1]).toEqual({ role: 'assistant', text: 'answer 2', event_ids: [20, 21] })
    expect(history[5]).toEqual({ role: 'assistant', text: 'answer 4', event_ids: [40, 41] })
  })

  it('keeps only the chip edit of an answer it replaced, and skips pending and failed answers', () => {
    const entries = [
      user('weekend'),
      answer(result({ answer: 'first', picks: [pick(1)] })),
      answer(result({ answer: 'edited', picks: [pick(2), pick(3)] }), { heading: 'Without “This weekend”' }),
      user('and then'),
      { id: 'p', role: 'assistant', question: 'and then', history: [], pending: true },
      { id: 'e', role: 'assistant', question: 'x', history: [], error: 'Something went wrong' },
    ]
    expect(historyFor(entries)).toEqual([
      { role: 'user', text: 'weekend' },
      { role: 'assistant', text: 'edited', event_ids: [2, 3] },
      { role: 'user', text: 'and then' },
    ])
  })

  it('cuts texts to 600 characters and ids to six', () => {
    const many = result({ answer: 'a'.repeat(900), picks: [1, 2, 3, 4, 5, 6, 7].map((id) => pick(id)) })
    const [, said] = historyFor([user('b'.repeat(700)), answer(many)])
    expect(historyFor([user('b'.repeat(700))])[0].text).toHaveLength(600)
    expect(said.text).toHaveLength(600)
    expect(said.event_ids).toEqual([1, 2, 3, 4, 5, 6])
  })

  it('points "the first one" at the closest events when nothing fit', () => {
    const none = result({ status: 'nothing_fits', picks: [], more: { taste: [pick(5), pick(6)], question: [pick(7, 'question')] } })
    expect(shownIds(none)).toEqual([7, 5, 6])
    expect(shownIds(result())).toEqual([1, 2])
    expect(shownIds(null)).toEqual([])
  })

  it('asks a new question with the turns before it and the last plan, replanning', () => {
    const last = plan({ when: 'this_weekend' })
    const entries = [user('weekend?'), answer(result({ plan: last }))]
    expect(lastPlan(entries)).toBe(last)
    expect(lastPlan([])).toBeNull()
    expect(questionRequest(entries, '  what about next week?  ')).toEqual({
      question: 'what about next week?',
      history: historyFor(entries),
      previous_plan: last,
      replan: true,
    })
    expect(questionRequest([], 'x'.repeat(600)).question).toHaveLength(500)
  })

  it('removes a chip by asking the same question with the same turns and the plan without it', () => {
    const history = [{ role: 'user', text: 'earlier' }]
    const entry = answer(result({ plan: plan({ when: 'this_weekend', categories: ['arts'], relaxed: ['time_of_day'] }) }), {
      question: "What's on this weekend?",
      history,
    })
    const [when] = planChips(entry.result.plan)
    const request = chipRequest(entry, when)
    expect(request.question).toBe("What's on this weekend?")
    expect(request.history).toBe(history)
    expect(request.replan).toBe(false)
    expect(request.previous_plan).toMatchObject({ when: 'any', date_from: null, date_to: null, categories: ['arts'] })
    // The server sets these; an edit never sends them back.
    expect(request.previous_plan).not.toHaveProperty('start_after')
    expect(request.previous_plan).not.toHaveProperty('relaxed')
    expect(withoutHeading(when)).toBe('Without “This weekend”')
  })
})

describe('the plan as chips', () => {
  it('shows each filter the search applied, in order', () => {
    const chips = planChips(plan({
      when: 'this_weekend', time_of_day: 'evening', categories: ['arts'], subcategories: ['music-concert'],
      tags: ['food-provided'], sources: ['harvard_seas'], only_saved: true,
    }))
    expect(chips.map((c) => c.label)).toEqual(['This weekend', 'Evening', 'Arts & Culture', 'Music', 'Food provided', 'Harvard SEAS', 'Your plans'])
    expect(chips.every((c) => !c.relaxed)).toBe(true)
    expect(new Set(chips.map((c) => c.key)).size).toBe(chips.length)
  })

  it('has none for an answer that was not a search', () => {
    expect(planChips(plan({ intent: 'about_shown_events', when: 'today' }))).toEqual([])
    expect(planChips(plan({ intent: 'off_topic' }))).toEqual([])
    expect(planChips(plan())).toEqual([])
    expect(planChips(null)).toEqual([])
  })

  it('folds several kinds of event into one chip, which removes them all', () => {
    // "any talks about AI this week?" as the live planner reads it.
    const full = plan({ when: 'next_7_days', categories: ['academic'], subcategories: ['lecture', 'seminar-colloquium', 'industry-talk', 'panel-discussion', 'book-talk'] })
    const chips = planChips(full)
    expect(chips.map((c) => c.label)).toEqual(['Next 7 days', 'Academic', 'Lecture + 4 more'])
    const group = chips[2]
    expect(group.full).toBe('Lecture, Seminar / colloquium, Industry talk, Panel and Book talk')
    expect(withoutChip(full, group).subcategories).toEqual([])
    expect(withoutChip(full, group).categories).toEqual(['academic'])
    expect(withoutHeading(group)).toBe('Without “Lecture + 4 more”')
    // One kind stays its own chip; tags fold from three.
    expect(planChips(plan({ subcategories: ['career-fair'] })).map((c) => c.label)).toEqual(['Career fair'])
    expect(planChips(plan({ tags: ['free', 'food-provided'] })).map((c) => c.label)).toEqual(['Free', 'Food provided'])
    expect(planChips(plan({ tags: ['grad-students', 'food-provided', 'walk-in'] })).map((c) => c.label)).toEqual(['Grad students + 2 more'])
    // Dropped by the search: one struck-through chip, not five.
    const dropped = planChips(plan({ subcategories: ['lecture', 'panel-discussion'], relaxed: ['subcategories'] }))
    expect(dropped).toHaveLength(1)
    expect(dropped[0].relaxed).toBe(true)
  })

  it('marks what the search had to drop', () => {
    const chips = planChips(plan({ when: 'today', time_of_day: 'morning', subcategories: ['lecture'], tags: ['free'], relaxed: ['time_of_day', 'window', 'subcategories', 'tags'] }))
    expect(Object.fromEntries(chips.map((c) => [c.kind, c.relaxed]))).toEqual({ when: true, time_of_day: true, subcategories: true, tags: true })
  })

  it('names dates the user asked for', () => {
    // In the viewer's locale: "Dec 3" in the US, "3 Dec" elsewhere.
    const day = (d) => new Date(2026, 11, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
    expect(whenLabel(plan({ when: 'specific_dates', date_from: '2026-12-03', date_to: '2026-12-03' }))).toBe(day(3))
    expect(whenLabel(plan({ when: 'specific_dates', date_from: '2026-12-03', date_to: '2026-12-05' }))).toBe(`${day(3)} – ${day(5)}`)
    expect(whenLabel(plan({ when: 'specific_dates', date_from: null, date_to: null }))).toBe('')
    expect(whenLabel(plan({ when: 'next_7_days' }))).toBe('Next 7 days')
    expect(whenLabel(plan())).toBe('')
  })

  it('takes each kind of chip out of the plan', () => {
    const full = plan({ when: 'today', time_of_day: 'evening', categories: ['arts', 'social'], tags: ['free'], sources: ['harvard_hks'], only_saved: true })
    const chips = planChips(full)
    const without = (kind, value) => withoutChip(full, chips.find((c) => c.kind === kind && (value === undefined || c.value === value)))
    expect(without('time_of_day').time_of_day).toBe('any')
    expect(without('categories', 'arts').categories).toEqual(['social'])
    expect(without('tags').tags).toEqual([])
    expect(without('sources').sources).toEqual([])
    expect(without('only_saved').only_saved).toBe(false)
    expect(full.categories).toEqual(['arts', 'social']) // the plan itself is left alone
  })
})

describe('the line under the chips', () => {
  it("is the backend's own note, and nothing when it sent none", () => {
    expect(answerNote(result({ note: 'Only 2 in the evening, so I also looked at other times of day.' })))
      .toBe('Only 2 in the evening, so I also looked at other times of day.')
    expect(answerNote(result({ note: null, plan: plan({ time_of_day: 'evening', relaxed: ['time_of_day'] }) }))).toBeNull()
    expect(answerNote(result({ note: '  ' }))).toBeNull()
    // An answer from before the field: the struck chips say what was dropped, Chat writes no line of its own.
    expect(answerNote(result({ plan: plan({ time_of_day: 'evening', relaxed: ['time_of_day'] }) }))).toBeNull()
    expect(answerNote(null)).toBeNull()
  })
})

describe("friends' plans and popularity", () => {
  it('shows friends going, each friend named, and Popular as chips', () => {
    expect(planChips(plan({ friends: true, friend_names: [] })).map((c) => c.label)).toEqual(['Friends going'])
    expect(planChips(plan({ friends: true, friend_names: ['maya', 'rv3pw_ben'], popular: true, when: 'this_weekend' })).map((c) => c.label))
      .toEqual(['This weekend', "@maya's plans", "@rv3pw_ben's plans", 'Popular'])
    expect(planChips(plan({ friends: false, friend_names: ['maya'] }))).toEqual([]) // names only mean something with friends
    expect(planChips(plan({ friends: true, popular: true, only_saved: true })).every((c) => !c.relaxed)).toBe(true)
  })

  it('takes them out of the plan: friends off with their names, one name, popular off', () => {
    const named = plan({ friends: true, friend_names: ['maya', 'ben'], popular: true })
    const chips = planChips(named)
    const maya = withoutChip(named, chips.find((c) => c.value === 'maya'))
    expect(maya).toMatchObject({ friends: true, friend_names: ['ben'], popular: true })
    const last = withoutChip({ ...named, friend_names: ['ben'] }, { kind: 'friend_names', value: 'ben' })
    expect(last).toMatchObject({ friends: true, friend_names: [] }) // a step wider: every friend's plans
    expect(withoutChip(named, chips.find((c) => c.kind === 'popular'))).toMatchObject({ popular: false, friends: true })
    const all = plan({ friends: true, friend_names: [] })
    expect(withoutChip(all, planChips(all)[0])).toMatchObject({ friends: false, friend_names: [] })
    expect(withoutChip(all, planChips(all)[0])).not.toHaveProperty('relaxed')
    // Sent back as asked, with replan false.
    const entry = answer(result({ plan: named }), { question: 'what are my friends going to?', history: [] })
    expect(chipRequest(entry, chips[0])).toMatchObject({ replan: false, previous_plan: { friend_names: ['ben'] } })
  })

  it('names the taste channel for the plan: Coming up without the taste, Popular when people are going', () => {
    const going = (n) => ({ event: event(1, { going_count: n }), why: 'x', via: 'taste' })
    expect(viaChip(going(0), plan())).toMatchObject({ label: 'For you' })
    expect(viaChip(going(0), plan({ use_taste: false }))).toMatchObject({ label: 'Coming up' })
    expect(viaChip({ ...going(0), via: 'both' }, plan({ use_taste: false }))).toMatchObject({ label: 'Matches your question' })
    expect(viaChip(going(POPULAR_MIN_GOING), plan({ popular: true }))).toMatchObject({ label: 'Popular' })
    expect(viaChip({ ...going(5), via: 'both' }, plan({ popular: true }))).toMatchObject({ label: 'Popular & your question' })
    // "Popular" only when the counts back it.
    expect(viaChip(going(1), plan({ popular: true }))).toMatchObject({ label: 'For you' })
    expect(viaChip(going(1), plan({ popular: true, use_taste: false }))).toMatchObject({ label: 'Coming up' })
    expect(viaChip(pick(2, 'question'), plan({ use_taste: false }))).toMatchObject({ label: 'Matches your question' })
    expect(viaChip(pick(2, 'shown'), plan())).toMatchObject({ label: 'From your last answer' })
    expect(viaChip(pick(2, 'nope'), plan())).toBeNull()
    for (const via of ['taste', 'question', 'both', 'shown']) expect(viaChip(pick(1, via), plan()).hint).toBeTruthy()
    // A search of friends' plans: the friends line says whose, so the taste channel says nothing.
    expect(viaChip(going(3), plan({ friends: true }))).toBeNull()
    expect(viaChip({ ...going(3), via: 'both' }, plan({ friends: true, popular: true }))).toMatchObject({ label: 'Matches your question' })
    expect(viaChip(pick(2, 'question'), plan({ friends: true }))).toMatchObject({ label: 'Matches your question' })
  })

  it('titles the taste row the same way', () => {
    const row = (n) => [{ event: event(1, { going_count: n }), why: '', via: 'taste' }]
    expect(moreTitles(plan(), row(0))).toEqual({ taste: 'More for you', question: 'More matching your question' })
    expect(moreTitles(plan({ use_taste: false }), row(0)).taste).toBe('More coming up')
    expect(moreTitles(plan({ popular: true }), row(3)).taste).toBe('More popular events')
    expect(moreTitles(plan({ popular: true }), row(0)).taste).toBe('More for you') // nobody going: not "popular"
    expect(moreTitles(plan({ popular: true, use_taste: false }), []).taste).toBe('More coming up')
    expect(moreTitles(null).taste).toBe('More for you')
    expect(moreTitles(plan({ friends: true, popular: true }), row(3)).taste).toBe("More of your friends' plans")
  })

  it("leaves code's taste whys out when the student asked to leave their taste out", () => {
    const taste = pick(1, 'taste', 'You asked for arts & culture events')
    expect(pickWhy(taste, plan(), { codeWritten: true })).toBe('You asked for arts & culture events')
    expect(pickWhy(taste, plan({ use_taste: false }), { codeWritten: true })).toBe('')
    expect(pickWhy(taste, plan({ use_taste: false }))).toBe('You asked for arts & culture events') // the model's own words stay
    expect(pickWhy(pick(2, 'question', 'Matches your question'), plan({ use_taste: false }), { codeWritten: true })).toBe('Matches your question')
  })
})

describe("a card's category", () => {
  it('is its own, and leads with the one a category filter matched when that is not its own', () => {
    const talk = event(1, { category: 'career', categories: ['career', 'academic'] })
    expect(cardCategories(talk, plan())).toEqual(['career'])
    expect(cardCategories(talk, plan({ categories: ['career'] }))).toEqual(['career'])
    expect(cardCategories(talk, plan({ categories: ['academic'] }))).toEqual(['academic', 'career'])
    expect(cardCategories(talk, plan({ categories: ['arts'] }))).toEqual(['career']) // relaxed away: its own only
    expect(cardCategories(event(2, { category: null }), plan({ categories: ['academic'] }))).toEqual([])
    expect(cardCategories(event(3, { category: 'arts' }), null)).toEqual(['arts'])
  })
})

describe('picks and More rows', () => {
  it('lays picks out by count', () => {
    expect([0, 1, 2, 3, 4, 5, 6].map(pickLayout)).toEqual(['none', 'hero', 'row', 'row', 'grid', 'grid', 'grid'])
  })

  it('lists an answer only about the events shown before as compact rows, not their cards again', () => {
    expect(answerLayout([pick(1, 'shown')])).toBe('compact')
    expect(answerLayout([pick(1, 'shown'), pick(2, 'shown')])).toBe('compact')
    // A new event among them: the cards, by count.
    expect(answerLayout([pick(1, 'shown'), pick(2, 'question')])).toBe('row')
    expect(answerLayout([pick(1, 'taste')])).toBe('hero')
    expect(answerLayout([])).toBe('none')
    expect(answerLayout(undefined)).toBe('none')
  })

  it('shows every event once: picks first, then the question row, then the taste row', () => {
    const res = result({
      picks: [pick(1)],
      more: { taste: [pick(1), pick(2), pick(3)], question: [pick(3, 'question'), pick(4, 'question')] },
    })
    const { taste, question } = moreSections(res)
    expect(question.map((p) => p.event.id)).toEqual([3, 4])
    expect(taste.map((p) => p.event.id)).toEqual([2])
    expect(conversationEvents([answer(res), answer(result({ picks: [pick(4), pick(9)] }))]).map((e) => e.id)).toEqual([1, 3, 4, 2, 9])
  })
})

describe('decisions from the event bus', () => {
  it('reaches every card that shows the event, picks and More rows alike', () => {
    const entries = [user('q'), answer(result({ picks: [pick(1), pick(2)], more: { taste: [pick(3)], question: [pick(1, 'question')] } }))]
    const next = applyToEntries(entries, { ...event(1), rsvp_status: 'going', liked: true, title: 'ignored' })
    expect(next).not.toBe(entries)
    const res = next[1].result
    expect(res.picks[0].event).toMatchObject({ rsvp_status: 'going', liked: true, title: 'Event 1' })
    expect(res.events[0]).toBe(res.picks[0].event)
    expect(res.more.question[0].event.rsvp_status).toBe('going')
    expect(res.picks[1]).toBe(entries[1].result.picks[1]) // untouched cards stay the same objects
  })

  it('returns the same entries when no card shows it, and keeps a removed event on its card', () => {
    const entries = [answer(result())]
    expect(applyToEntries(entries, { ...event(99), liked: true })).toBe(entries)
    expect(applyToEntries(entries, { id: 1, removed: true })).toBe(entries)
    expect(applyToEntries(entries, { ...event(1) })).toBe(entries) // nothing changed
  })
})

describe('the conversation in sessionStorage', () => {
  afterEach(() => sessionStorage.clear())

  it('keeps one conversation per account', () => {
    const entries = [user('hi', 'u1'), answer(result(), { id: 'a1' })]
    saveConversation('Maya@College.edu', entries)
    expect(loadConversation('maya@college.edu')).toEqual(entries)
    expect(loadConversation('theo@college.edu')).toEqual([])
    expect(storageKey('Maya@College.edu')).toBe('yardbird.chat.maya@college.edu')
    saveConversation('maya@college.edu', [])
    expect(sessionStorage.getItem(storageKey('maya@college.edu'))).toBeNull()
  })

  it('turns an answer interrupted by a reload into one the user can retry', () => {
    const request = { question: 'q', history: [], previous_plan: null, replan: true }
    saveConversation('a@b.c', [{ id: 'p1', role: 'assistant', question: 'q', history: [], pending: true, request }])
    const [entry] = loadConversation('a@b.c')
    expect(entry.pending).toBe(false)
    expect(entry.error).toMatch(/interrupted/)
    expect(entry.request).toEqual(request)
  })

  it('survives broken storage', () => {
    sessionStorage.setItem(storageKey('a@b.c'), '{not json')
    expect(loadConversation('a@b.c')).toEqual([])
    sessionStorage.setItem(storageKey('a@b.c'), '{"an":"object"}')
    expect(loadConversation('a@b.c')).toEqual([])
    expect(loadConversation('')).toEqual([])
  })
})
