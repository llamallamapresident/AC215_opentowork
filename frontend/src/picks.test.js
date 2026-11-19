// picks.js: when the daily pop-up may open by itself, what this browser remembers about
// today's pop-up, which picks are still open, and the card's words. (The pop-up itself is
// tested in dailypicks.test.js.)
import { afterEach, describe, expect, it } from 'vitest'
import {
  AUTO_OPEN_PATHS,
  CALM_WINDOW_MS,
  canAutoOpen,
  detailsText,
  firstVisit,
  gateBlocked,
  gateMemory,
  goingText,
  isTextField,
  markFirstVisit,
  nextOpenIndex,
  nyDay,
  openPicks,
  pagerText,
  popupOff,
  promoChip,
  rememberGate,
  showPill,
  soonText,
  stateWords,
} from './picks.js'

const event = (id, extra = {}) => ({ id, title: `Event ${id}`, rsvp_status: 'none', liked: false, ...extra })
const pick = (id, extra = {}) => ({ event: event(id, extra), why: `Why ${id}`, via: 'taste' })

describe('when the pop-up may open by itself', () => {
  const calm = { pathname: '/', search: '', arrivedAfter: 300, interacted: false, dialogOpen: false, focusInField: false, seen: false, memory: { opened: false, dismissed: false }, off: false }

  it('opens at a calm moment of a browsing page', () => {
    expect(AUTO_OPEN_PATHS).toEqual(['/', '/catalog', '/social', '/saved'])
    for (const pathname of AUTO_OPEN_PATHS) expect(canAutoOpen({ ...calm, pathname })).toBe(true)
    expect(canAutoOpen({ ...calm, arrivedAfter: CALM_WINDOW_MS })).toBe(true)
  })

  it('never interrupts', () => {
    const not = (change) => expect(canAutoOpen({ ...calm, ...change })).toBe(false)
    not({ pathname: '/chat' })
    not({ pathname: '/profile' })
    not({ pathname: '/manage' })
    not({ arrivedAfter: CALM_WINDOW_MS + 1 }) // the picks came too late
    not({ interacted: true })
    not({ dialogOpen: true })
    not({ focusInField: true })
    not({ search: '?event=12' })
    not({ seen: true }) // shown today already, maybe on another device
    not({ memory: { opened: true } })
    not({ memory: { dismissed: true } })
    not({ off: true })
    not({ firstVisit: true }) // the visit that finished the quiz: the deck first, with the pill
  })

  it('remembers the visit that finished the quiz, for that day and account only', () => {
    sessionStorage.clear()
    expect(firstVisit('maya@college.edu', '2026-11-18')).toBe(false)
    markFirstVisit('Maya@College.edu', '2026-11-18')
    expect(firstVisit('maya@college.edu', '2026-11-18')).toBe(true)
    expect(firstVisit('maya@college.edu', '2026-11-19')).toBe(false) // the next day opens as usual
    expect(firstVisit('theo@college.edu', '2026-11-18')).toBe(false)
    sessionStorage.clear()
  })

  it('waits for the model: a first visit of the day whose picks take a few seconds still opens', () => {
    expect(CALM_WINDOW_MS).toBeGreaterThanOrEqual(5000)
    expect(canAutoOpen({ ...calm, arrivedAfter: 3200 })).toBe(true)
  })

  it('offers the pill while there is something to offer and it was not waved away', () => {
    expect(showPill({ left: 2, memory: { opened: false, dismissed: false }, off: false })).toBe(true)
    expect(showPill({ left: 0, memory: {}, off: false })).toBe(false)
    // Closed with picks left: the pill keeps them one tap away.
    expect(showPill({ left: 2, memory: { opened: true }, off: false })).toBe(true)
    expect(showPill({ left: 2, memory: { dismissed: true }, off: false })).toBe(false)
    expect(showPill({ left: 2, memory: {}, off: true })).toBe(false)
  })

  it('never shows over the questionnaire or the admin area', () => {
    expect(gateBlocked('/welcome')).toBe(true)
    expect(gateBlocked('/manage')).toBe(true)
    expect(gateBlocked('/manage/users')).toBe(true)
    expect(gateBlocked('/')).toBe(false)
    expect(gateBlocked('/managers')).toBe(false)
    expect(gateBlocked('/chat')).toBe(false)
  })

  it('knows a field the user types into', () => {
    const el = (html) => {
      const box = document.createElement('div')
      box.innerHTML = html
      return box.firstElementChild
    }
    expect(isTextField(el('<textarea></textarea>'))).toBe(true)
    expect(isTextField(el('<input type="search">'))).toBe(true)
    expect(isTextField(el('<input>'))).toBe(true)
    expect(isTextField(el('<select></select>'))).toBe(true)
    expect(isTextField(el('<input type="checkbox">'))).toBe(false)
    expect(isTextField(el('<button>x</button>'))).toBe(false)
    expect(isTextField(document.body)).toBe(false)
    expect(isTextField(null)).toBe(false)
  })
})

describe('what this browser remembers', () => {
  afterEach(() => localStorage.clear())

  it('reads the switch that turns the pop-up off', () => {
    expect(popupOff()).toBe(false)
    localStorage.setItem('yardbird.popup', 'off')
    expect(popupOff()).toBe(true)
  })

  it('remembers today per account, and forgets yesterday', () => {
    expect(gateMemory('maya@x.edu', '2026-11-18')).toEqual({ opened: false, dismissed: false })
    rememberGate('Maya@x.edu', '2026-11-18', { opened: true })
    expect(gateMemory('maya@x.edu', '2026-11-18')).toEqual({ opened: true, dismissed: false })
    rememberGate('maya@x.edu', '2026-11-18', { dismissed: true })
    expect(gateMemory('maya@x.edu', '2026-11-18')).toEqual({ opened: true, dismissed: true })
    expect(gateMemory('maya@x.edu', '2026-11-19')).toEqual({ opened: false, dismissed: false })
    expect(gateMemory('theo@x.edu', '2026-11-18')).toEqual({ opened: false, dismissed: false })
    rememberGate('maya@x.edu', '2026-11-19', { dismissed: true })
    expect(gateMemory('maya@x.edu', '2026-11-19')).toEqual({ opened: false, dismissed: true })
  })

  it("counts days on Yardbird's clock, New York's", () => {
    expect(nyDay(new Date('2026-11-19T03:30:00Z'))).toBe('2026-11-18') // 10:30 PM the evening before
    expect(nyDay(new Date('2026-11-19T05:30:00Z'))).toBe('2026-11-19')
    expect(nyDay(new Date('2026-07-04T03:59:00Z'))).toBe('2026-07-03') // summer time
  })
})

describe('the picks', () => {
  it('offers only the picks the user has not decided on anywhere', () => {
    const day = {
      picks: [pick(1), pick(2, { rsvp_status: 'going' }), pick(3, { liked: true }), pick(4, { dismissed: { rsvp_status: 'none', liked: false } }), pick(5, { rsvp_status: 'interested' })],
    }
    expect(openPicks(day).map((p) => p.event.id)).toEqual([1])
    expect(openPicks(null)).toEqual([])
  })

  it('moves on to the next open pick, wrapping, or says none is left', () => {
    const picks = [pick(1), pick(2, { liked: true }), pick(3)]
    expect(nextOpenIndex(picks, 0)).toBe(2)
    expect(nextOpenIndex(picks, 2)).toBe(0)
    expect(nextOpenIndex([pick(1, { liked: true }), pick(2, { rsvp_status: 'going' })], 0)).toBe(-1)
    expect(nextOpenIndex([], 0)).toBe(-1)
  })

  it('labels the assistant’s own picks, and the fallback or a newcomer’s as popular', () => {
    expect(promoChip({ mode: 'ai', personalized: true })).toEqual({ text: 'Picked for you today', sparkle: true })
    expect(promoChip({ mode: 'fallback', personalized: true })).toEqual({ text: 'Popular this week', sparkle: false })
    expect(promoChip({ mode: 'ai', personalized: false })).toEqual({ text: 'Popular this week', sparkle: false })
  })

  it('words the pager, the headcount and the states', () => {
    expect(pagerText(1, 3)).toBe('Pick 2 of 3')
    expect(goingText(event(1, { going_count: 42 }))).toBe('42 going')
    expect(goingText(event(1, { going_count: 0 }))).toBe('')
    expect(stateWords(event(1, { rsvp_status: 'going' }))).toBe('Going')
    expect(stateWords(event(1, { rsvp_status: 'interested' }))).toBe('Maybe')
    expect(stateWords(event(1, { liked: true }))).toBe('Interested')
    expect(stateWords(event(1))).toBe('')
  })

  it('keeps "how soon" only when the date does not already say it', () => {
    expect(soonText('Today · 6:00 PM', 'Starts in 2 hours')).toBe('Starts in 2 hours')
    expect(soonText('Tomorrow · 9:30 AM', 'Tomorrow')).toBe('')
    expect(soonText('Sat Nov 21 · 2:00 PM', 'In 3 days')).toBe('In 3 days')
    expect(soonText('Today · 6:00 PM', 'Ended')).toBe('')
  })

  it('cuts a long description at a word, at about 600 characters', () => {
    expect(detailsText('  Short   text.  ')).toBe('Short text.')
    const long = detailsText('word '.repeat(200))
    expect(long.length).toBeLessThanOrEqual(601)
    expect(long.endsWith('word…')).toBe(true)
    expect(detailsText(null)).toBe('')
  })
})
