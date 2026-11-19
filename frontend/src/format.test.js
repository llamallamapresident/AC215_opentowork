import { describe, expect, it } from 'vitest'
import taxonomy from '../../contracts/taxonomy.json'
import targets from '../../contracts/fixtures/targets.json'
import {
  DECISION_LABELS,
  categoryLabel,
  dayKey,
  decisionState,
  eventPlace,
  eventSpan,
  formatDuration,
  formatTimeRange,
  formatWhen,
  formatRange,
  formatWhenLong,
  friendsGoingText,
  googleCalendarUrl,
  groupByDay,
  hostOf,
  icsContent,
  icsFileName,
  isMultiDay,
  jumpTarget,
  monthGrid,
  mapsUrl,
  outlookCalendarUrl,
  prettySourceId,
  prettyTag,
  runsOn,
  sourceLabel,
  splitByRunning,
  tagGroup,
  tagLabel,
  timeUntil,
  userInitials,
  whenShort,
  relativeDay, compactTimeRange, clockTime, deckWhen,
  isRecurring, isUnderWay, underWay,
} from './format.js'

// How many hours the Google Calendar entry lasts.
function calendarHours(event) {
  const [from, to] = new URL(googleCalendarUrl({ title: 'x', ...event })).searchParams.get('dates').split('/')
  const parse = (s) => Date.UTC(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8), +s.slice(9, 11), +s.slice(11, 13))
  return (parse(to) - parse(from)) / 3_600_000
}

describe('format', () => {
  it('turns a source id into a name', () => {
    expect(prettySourceId('career_center')).toBe('Career Center')
    expect(prettySourceId('harvard_seas')).toBe('Harvard SEAS')
  })

  it('makes tags and links readable', () => {
    expect(prettyTag('free-food')).toBe('free food')
    expect(hostOf('https://www.hks.harvard.edu/events/x')).toBe('hks.harvard.edu')
    expect(hostOf('not a url')).toBe('not a url')
  })

  it('shows only the start time when there is no end', () => {
    expect(formatTimeRange('2026-10-14T11:00:00-04:00', null)).not.toContain('–')
    expect(formatTimeRange('2026-10-14T11:00:00-04:00', '2026-10-14T15:00:00-04:00')).toContain('–')
  })

  it('builds a Google Calendar link in UTC', () => {
    const url = new URL(
      googleCalendarUrl({
        title: 'Fair',
        start_time: '2026-10-14T11:00:00-04:00',
        end_time: '2026-10-14T15:00:00-04:00',
        description: null,
        location_name: 'Ballroom',
        location_address: null,
      }),
    )
    expect(url.searchParams.get('dates')).toBe('20261014T150000Z/20261014T190000Z')
    expect(url.searchParams.get('location')).toBe('Ballroom')
  })

  it('makes a calendar event one hour long when there is no end time', () => {
    const url = new URL(googleCalendarUrl({ title: 'Talk', start_time: '2026-10-14T11:00:00-04:00', end_time: null }))
    expect(url.searchParams.get('dates')).toBe('20261014T150000Z/20261014T160000Z')
  })

  it('builds an Outlook link with the same times', () => {
    const url = new URL(
      outlookCalendarUrl({ title: 'Fair', start_time: '2026-10-14T11:00:00-04:00', end_time: null, location_name: 'Ballroom' }),
    )
    expect(url.hostname).toBe('outlook.office.com')
    expect(url.searchParams.get('subject')).toBe('Fair')
    expect(url.searchParams.get('startdt')).toBe('2026-10-14T15:00:00.000Z')
    expect(url.searchParams.get('enddt')).toBe('2026-10-14T16:00:00.000Z')
    expect(url.searchParams.get('location')).toBe('Ballroom')
    expect(url.searchParams.has('allday')).toBe(false)
  })

  it('writes an .ics file with escaped text and folded lines', () => {
    const ics = icsContent(
      {
        id: 7,
        title: 'Fair; tech, engineering',
        description: 'Line one\nline two. ' + 'x'.repeat(120),
        start_time: '2026-10-14T11:00:00-04:00',
        end_time: '2026-10-14T15:00:00-04:00',
        location_name: 'Ballroom',
        source_url: 'https://example.edu/fair',
      },
      new Date('2026-10-01T00:00:00Z'),
    )
    const lines = ics.split('\r\n')
    expect(lines[0]).toBe('BEGIN:VCALENDAR')
    expect(lines).toContain('DTSTART:20261014T150000Z')
    expect(lines).toContain('DTEND:20261014T190000Z')
    expect(lines).toContain('SUMMARY:Fair\\; tech\\, engineering')
    expect(lines).toContain('UID:yardbird-event-7@yardbird')
    expect(lines.every((line) => line.length <= 75)).toBe(true)
    // Unfolding (dropping each line break and the space after it) restores the text.
    expect(ics.replace(/\r\n /g, '')).toContain('DESCRIPTION:Line one\\nline two.')
    expect(icsFileName({ title: 'Fall Career Fair: Tech & Engineering' })).toBe('fall-career-fair-tech-engineering.ics')
  })

  it('adds an all-day event as whole dates', () => {
    const week = { title: 'Week', start_time: at(10, 13), end_time: at(10, 17), tags: ['all-day'] }
    expect(new URL(googleCalendarUrl(week)).searchParams.get('dates')).toBe('20261013/20261017')
    const outlook = new URL(outlookCalendarUrl(week)).searchParams
    expect([outlook.get('startdt'), outlook.get('enddt'), outlook.get('allday')]).toEqual(['2026-10-13', '2026-10-17', 'true'])
    expect(icsContent(week)).toContain('DTSTART;VALUE=DATE:20261013\r\nDTEND;VALUE=DATE:20261017')
  })

  it('encodes the place for Google Maps', () => {
    expect(mapsUrl('Hall B, 1 Oxford St')).toContain('Hall%20B%2C%201%20Oxford%20St')
  })
})

// Local times, so these hold in any time zone the tests run in.
const at = (month, day, hour = 0, minute = 0) => new Date(2026, month - 1, day, hour, minute).toISOString()

describe('when an event happens', () => {
  it('reads a midnight end as exclusive', () => {
    const week = eventSpan({ start_time: at(10, 13), end_time: at(10, 17), tags: ['all-day'] })
    expect(week.multiDay).toBe(true)
    expect(week.days).toBe(4) // World Mental Health Week: Oct 13 to 16
    expect(eventSpan({ start_time: at(10, 15), end_time: at(10, 16) }).multiDay).toBe(false)
  })

  it('does not call an overnight event multi-day', () => {
    expect(eventSpan({ start_time: at(10, 29, 21), end_time: at(10, 30, 1) }).multiDay).toBe(false)
    expect(eventSpan({ start_time: at(10, 29, 9), end_time: at(10, 30, 17) }).multiDay).toBe(true)
  })

  it('shows the end on the tile line', () => {
    const now = new Date(2026, 9, 1)
    expect(formatWhen({ start_time: at(10, 15, 9), end_time: at(10, 15, 10, 30) }, now)).toMatch(/–/)
    expect(formatWhen({ start_time: at(10, 15), end_time: at(10, 16), tags: ['all-day'] }, now)).toMatch(/All day$/)
    const week = { start_time: at(10, 13), end_time: at(10, 17), tags: ['all-day'] }
    expect(formatWhen(week, now)).not.toMatch(/·/) // a date range, no time
    expect(formatWhen(week, new Date(2026, 9, 14))).toMatch(/^Ongoing · until /)
  })

  it('describes a multi-day event in the panel', () => {
    const { sub } = formatWhenLong({ start_time: at(10, 13), end_time: at(10, 17), tags: ['all-day'] })
    expect(sub).toBe('4 days · all day')
    expect(formatDuration(30)).toBe('4 weeks')
    expect(formatDuration(300)).toBe('About 10 months')
  })

  it('finds the multi-day events running on a day', () => {
    const fest = { start_time: at(10, 24, 10), end_time: at(10, 25, 18) }
    expect(isMultiDay(fest)).toBe(true)
    expect(isMultiDay({ start_time: at(10, 24, 10), end_time: at(10, 24, 18) })).toBe(false)
    expect([23, 24, 25, 26].map((d) => runsOn(fest, new Date(2026, 9, d, 15)))).toEqual([false, true, true, false])
    const week = { start_time: at(10, 13), end_time: at(10, 17), tags: ['all-day'] } // midnight end: through the 16th
    expect([16, 17].map((d) => runsOn(week, new Date(2026, 9, d)))).toEqual([true, false])
  })

  it('splits multi-day events into running and upcoming', () => {
    const now = new Date(2026, 9, 15, 12)
    const events = [
      { id: 1, start_time: at(10, 20), end_time: at(10, 23) },
      { id: 2, start_time: at(9, 1), end_time: at(12, 1) },
      { id: 3, start_time: at(10, 1), end_time: at(10, 18) },
      { id: 4, start_time: at(10, 17), end_time: at(10, 19) },
    ]
    const { running, upcoming } = splitByRunning(events, now)
    expect(running.map((e) => e.id)).toEqual([3, 2]) // ending soonest first
    expect(upcoming.map((e) => e.id)).toEqual([4, 1])
    expect(formatRange(events[2], now)).toMatch(/^until /)
    expect(formatRange(events[0], now)).toMatch(/–/)
  })

  it('lays out a month for the calendar, Sunday first', () => {
    const weeks = monthGrid(2026, 9) // October 2026 starts on a Thursday
    expect(weeks[0].slice(0, 4)).toEqual([null, null, null, null])
    expect(weeks[0][4].getDate()).toBe(1)
    expect(weeks.flat().filter(Boolean)).toHaveLength(31)
    expect(weeks.every((week) => week.length === 7)).toBe(true)
  })

  it('jumps to the day, or the next day with events', () => {
    const groups = [{ key: '2026-10-16' }, { key: '2026-10-20' }]
    expect(jumpTarget(groups, '2026-10-16')).toBe('2026-10-16')
    expect(jumpTarget(groups, '2026-10-17')).toBe('2026-10-20')
    expect(jumpTarget(groups, '2026-10-21')).toBe(null)
    expect(jumpTarget([{ key: 'now' }, ...groups], dayKey(new Date()))).toBe('now')
  })

  it('groups by day, running events first', () => {
    const now = new Date(2026, 9, 15, 12)
    const events = [
      { id: 1, start_time: at(10, 16, 9) },
      { id: 2, start_time: at(10, 15, 18) },
      { id: 3, start_time: at(9, 1), end_time: at(12, 1) },
      { id: 4, start_time: at(10, 15, 9) },
      { id: 5, start_time: at(10, 20, 9) },
    ]
    const groups = groupByDay(events, now)
    expect(groups.map((g) => g.title).slice(0, 3)).toEqual(['Happening now', 'Today', 'Tomorrow'])
    expect(groups.map((g) => g.events.map((e) => e.id))).toEqual([[3], [4, 2], [1], [5]])
  })

  it('names the year of a day in another year', () => {
    const now = new Date(2026, 10, 18, 12)
    const groups = groupByDay([{ id: 1, start_time: at(11, 25, 9) }, { id: 2, start_time: new Date(2027, 3, 27, 12).toISOString() }], now)
    expect(groups[0].title).not.toMatch(/2026/)
    expect(groups[1].title).toMatch(/2027/)
    expect(formatWhen({ start_time: new Date(2027, 3, 27, 12).toISOString() }, now)).toMatch(/2027/)
    expect(formatWhen({ start_time: at(11, 25, 9) }, now)).not.toMatch(/2026|,/) // this year: no year, no commas
    expect(formatWhenLong({ start_time: new Date(2027, 3, 27, 12).toISOString() }, now).main).toMatch(/2027/)
  })
})

describe('where an event is', () => {
  const src = 'https://www.hks.harvard.edu/events/x'

  it('links a venue with an address to the map of that address', () => {
    const place = eventPlace({ location_name: 'Science Center', location_address: '1 Oxford St, Cambridge, MA' })
    expect(place.name).toBe('Science Center')
    expect(place.address).toBe('1 Oxford St, Cambridge, MA')
    expect(decodeURIComponent(place.href)).toContain('Science Center, 1 Oxford St, Cambridge, MA')
  })

  it('links a venue with only a name to that name near Harvard', () => {
    const place = eventPlace({ location_name: 'Malkin Penthouse' })
    expect(decodeURIComponent(place.href)).toContain('Malkin Penthouse, Harvard University, Cambridge, MA')
  })

  it('shows an online event as Online, linking to its page', () => {
    expect(eventPlace({ location_name: 'harvard.zoom.us/j/123', source_url: src })).toMatchObject({ name: 'Online', href: src, online: true })
    expect(eventPlace({ tags: ['virtual'], source_url: src })).toMatchObject({ name: 'Online', href: src })
    // Hybrid: the venue is the place.
    expect(eventPlace({ tags: ['virtual', 'hybrid'], location_name: 'Littauer 166' }).online).toBe(false)
  })

  it('has no place, or no link, when the event does not say', () => {
    expect(eventPlace({})).toBeNull()
    expect(eventPlace({ location_name: 'TBA' }).href).toBeNull()
  })
})

describe("the deck's date line", () => {
  const now = new Date(2026, 10, 3, 9) // Tuesday, Nov 3

  it('says Today, Tomorrow, then the weekday, then the date', () => {
    expect(relativeDay(at(11, 3, 18), now)).toBe('Today')
    expect(relativeDay(at(11, 4, 18), now)).toBe('Tomorrow')
    expect(relativeDay(at(11, 6, 18), now)).toBe('Friday')
    expect(relativeDay(at(11, 13, 18), now)).toMatch(/^Fri (Nov 13|13 Nov)$/) // the viewer's locale orders it, no commas
    expect(relativeDay(new Date(2027, 0, 8, 18).toISOString(), now)).toMatch(/2027/)
  })

  it('keeps the time short', () => {
    const h12 = { hour12: true }
    // A no-break space before AM/PM: a narrow line never leaves "PM" alone.
    const nb = (text) => text.replace(/ /g, ' ')
    expect(compactTimeRange(at(11, 13, 12), at(11, 13, 13), h12)).toBe(nb('12–1 PM'))
    expect(compactTimeRange(at(11, 13, 19, 30), at(11, 13, 21), h12)).toBe(nb('7:30–9 PM'))
    expect(compactTimeRange(at(11, 13, 9), at(11, 13, 14), h12)).toBe(nb('9 AM–2 PM'))
    expect(compactTimeRange(at(11, 13, 19), null, h12)).toBe(nb('7 PM'))
    expect(compactTimeRange(at(11, 13, 14), at(11, 13, 16), { hour12: false })).toBe('14:00–16:00')
    expect(clockTime(at(11, 13, 19, 30), h12)).toBe(nb('7:30 PM'))
    expect(clockTime(at(11, 13, 9), { hour12: false })).toBe('09:00')
  })

  it('prints only the start when the end is not after it', () => {
    const h12 = { hour12: true }
    // HGC Glee Club, Midwinter Revels: listed with the end equal to the start.
    expect(compactTimeRange(at(11, 20, 20), at(11, 20, 20), h12)).toBe('8 PM')
    expect(compactTimeRange(at(11, 20, 20), at(11, 20, 19), { hour12: false })).toBe('20:00')
    expect(formatTimeRange(at(11, 20, 20), at(11, 20, 20))).not.toContain('–')
    const same = { start_time: at(11, 20, 20), end_time: at(11, 20, 20) }
    expect(eventSpan(same).end).toBeNull()
    expect(formatWhen(same, new Date(2026, 10, 1))).not.toContain('–')
    expect(formatWhenLong(same).sub).not.toContain('–')
    expect(deckWhen(same, new Date(2026, 10, 1), h12).line).toMatch(/· 8 PM$/)
    // The calendar entry falls back to an hour, not zero minutes.
    expect(new URL(googleCalendarUrl({ title: 'x', ...same })).searchParams.get('dates')).toMatch(/T\d{6}Z\/\d{8}T\d{6}Z$/)
    expect(calendarHours(same)).toBe(1)
  })

  it('counts midnight to 23:59 as all day', () => {
    const now = new Date(2026, 10, 18)
    const dayWithoutArt = { start_time: at(12, 1), end_time: at(12, 1, 23, 59) }
    expect(eventSpan(dayWithoutArt)).toMatchObject({ allDay: true, multiDay: false, days: 1 })
    expect(formatWhen(dayWithoutArt, now)).toMatch(/· All day$/)
    expect(formatWhenLong(dayWithoutArt).sub).toBe('All day')
    expect(deckWhen(dayWithoutArt, now).line).toMatch(/· All day$/)
    expect(new URL(googleCalendarUrl({ title: 'x', ...dayWithoutArt })).searchParams.get('dates')).toBe('20261201/20261202')
    // A real time that happens to start at midnight is still timed.
    expect(eventSpan({ start_time: at(12, 1), end_time: at(12, 1, 2) }).allDay).toBe(false)
  })

  it('builds the tile and the line', () => {
    const when = deckWhen({ start_time: at(11, 13, 12), end_time: at(11, 13, 13) }, now, { hour12: true })
    expect(when.tile).toEqual({ month: 'NOV', day: 13 })
    expect(when.line).toMatch(/^Fri .*13.* · 12–1 PM$/)
    const allDay = { start_time: at(11, 4), end_time: at(11, 5), tags: ['all-day'] }
    expect(deckWhen(allDay, now).line).toBe('Tomorrow · All day')
  })
})

describe('names from the contracts', () => {
  it("names a source by its target's label, Yardbird for hand-added events, else title-cased", () => {
    expect(sourceLabel('harvard_seas')).toBe('Harvard SEAS')
    expect(sourceLabel('harvard_ocs')).toBe('Harvard Career Services')
    expect(sourceLabel('manual')).toBe('Yardbird')
    expect(sourceLabel('career_center')).toBe('Career Center')
    expect(sourceLabel(null)).toBe('')
    // Every target has a label, and prettySourceId is the same function under its old name.
    for (const target of targets) {
      expect(sourceLabel(target.source_id)).toBe(target.label)
      expect(prettySourceId(target.source_id)).toBe(target.label)
    }
  })

  it('names categories and tags as the taxonomy does', () => {
    expect(categoryLabel('arts')).toBe('Arts & Culture')
    expect(categoryLabel('wellness')).toBe('Wellness & Recreation')
    expect(categoryLabel('other')).toBe('Other')
    expect(categoryLabel('food-trucks')).toBe('Food trucks') // not in the taxonomy: readable anyway
    expect(categoryLabel(undefined)).toBe('')
    for (const category of taxonomy.categories) expect(categoryLabel(category.slug)).toBe(category.label)

    expect(tagLabel('food-provided')).toBe('Food provided') // a general tag
    expect(tagLabel('film-screening')).toBe('Film') // a subcategory
    expect(tagLabel('morning')).toBe('Morning') // taxonomy v2's timing tags
    expect(tagLabel('career')).toBe('Career') // a category slug in a taste bag
    expect(tagLabel('source:harvard_bkc')).toBe('Berkman Klein Center')
    expect(tagLabel('free-food')).toBe('Free food') // the extractor's vocabulary, or a keyword
    expect(tagLabel('')).toBe('')
    // Every general tag reads as the taxonomy names it, except `virtual`, which the app
    // calls "Online" everywhere (place lines, filters, the quiz).
    expect(tagLabel('virtual')).toBe('Online')
    for (const tag of taxonomy.general) {
      if (tag.slug !== 'virtual') expect(tagLabel(tag.slug)).toBe(tag.label)
    }
  })

  it("knows each general tag's group", () => {
    expect(tagGroup('evening')).toBe('timing')
    expect(tagGroup('afternoon')).toBe('timing')
    expect(tagGroup('free')).toBe('access')
    expect(tagGroup('in-person')).toBe('format')
    expect(tagGroup('lecture')).toBeNull() // a subcategory
  })
})

describe('friends and people', () => {
  const friends = (...names) => ({ friends_going: names.map((username, i) => ({ id: i + 1, username })) })

  it('says who is going: names, then a count', () => {
    expect(friendsGoingText(friends())).toBe('')
    expect(friendsGoingText({})).toBe('')
    // Usernames with their @, as Social, search and Settings write them.
    expect(friendsGoingText(friends('maya'))).toBe('@maya going')
    expect(friendsGoingText(friends('maya', 'sam'))).toBe('@maya and @sam going')
    expect(friendsGoingText(friends('maya', 'sam', 'lee'))).toBe('@maya and 2 friends going')
    expect(friendsGoingText(friends('maya', 'sam', 'lee', 'ana', 'bo'))).toBe('@maya and 4 friends going')
    expect(friendsGoingText([{ username: 'maya' }])).toBe('@maya going') // the list itself works too
  })

  it("takes a username's initials, splitting on underscores and spaces", () => {
    expect(userInitials('alice_demo')).toBe('AD')
    expect(userInitials('maya')).toBe('M')
    expect(userInitials('jo_ann_lee')).toBe('JA')
    expect(userInitials('_x_')).toBe('X')
    expect(userInitials('mary jane')).toBe('MJ')
    expect(userInitials('')).toBe('?')
    expect(userInitials(null)).toBe('?')
  })
})

describe('when, in a few words', () => {
  const now = new Date(2026, 10, 18, 9, 0) // Wednesday, Nov 18, 9:00
  const time = /(\d{1,2}(:\d{2})? [AP]M|\d{2}:\d{2})$/ // "6 PM", "9:30 AM" or "18:00", as the locale tells time

  it('says Today, Tomorrow, or the date, then the start time', () => {
    expect(whenShort({ start_time: at(11, 18, 18) }, now)).toMatch(new RegExp(`^Today · ${time.source}`))
    expect(whenShort({ start_time: at(11, 19, 9, 30) }, now)).toMatch(/^Tomorrow · /)
    expect(whenShort({ start_time: at(11, 21, 14) }, now)).toMatch(/^(Sat Nov 21|Sat 21 Nov) · /)
    expect(whenShort({ start_time: at(11, 21, 14) }, now)).not.toContain(',') // no locale commas
    expect(whenShort({ start_time: new Date(2027, 0, 9, 14).toISOString() }, now)).toMatch(/2027/)
  })

  it('says All day, and gives multi-day events their range', () => {
    const allDay = { start_time: at(11, 21), end_time: at(11, 22), tags: ['all-day'] }
    expect(whenShort(allDay, now)).toMatch(/^(Sat Nov 21|Sat 21 Nov) · All day$/)
    const fest = { start_time: at(11, 21, 10), end_time: at(11, 23, 18) }
    expect(whenShort(fest, now)).toMatch(/^(Sat Nov 21|Sat 21 Nov) – (Mon Nov 23|Mon 23 Nov)$/)
    const running = { start_time: at(11, 10), end_time: at(11, 23), tags: ['all-day'] } // through Sun Nov 22
    expect(whenShort(running, now)).toMatch(/^Until (Sun Nov 22|Sun 22 Nov)$/)
  })

  it('counts down: minutes, hours, then days', () => {
    expect(timeUntil({ start_time: at(11, 18, 9, 25) }, now)).toBe('Starts in 25 min')
    expect(timeUntil({ start_time: at(11, 18, 11, 10) }, now)).toBe('Starts in 2 hours')
    expect(timeUntil({ start_time: at(11, 18, 10, 0) }, now)).toBe('Starts in 1 hour')
    expect(timeUntil({ start_time: new Date(now.getTime() + 20_000).toISOString() }, now)).toBe('Starting now')
    expect(timeUntil({ start_time: at(11, 19, 8) }, now)).toBe('Tomorrow') // under 24 hours, but another day
    expect(timeUntil({ start_time: at(11, 21, 14) }, now)).toBe('In 3 days')
    expect(timeUntil({ start_time: at(12, 9, 14) }, now)).toBe('In 3 weeks')
  })

  it('says when it is on now, and when it is over', () => {
    expect(timeUntil({ start_time: at(11, 18, 8, 30), end_time: at(11, 18, 10) }, now)).toBe('Happening now')
    expect(timeUntil({ start_time: at(11, 18, 8, 30) }, now)).toBe('Happening now') // no end: an hour long
    expect(timeUntil({ start_time: at(11, 18, 7), end_time: at(11, 18, 8) }, now)).toBe('Ended')
    expect(timeUntil({ start_time: at(11, 18), end_time: at(11, 19), tags: ['all-day'] }, now)).toBe('Happening now')
  })
})

describe('the words for decisions', () => {
  it('has one action and one state per decision', () => {
    expect(DECISION_LABELS.going).toEqual({ action: "I'll go", state: 'Going' })
    expect(DECISION_LABELS.interested).toEqual({ action: 'Maybe', state: 'Maybe' })
    expect(DECISION_LABELS.liked).toEqual({ action: 'Interested', state: 'Interested', symbol: '♥' })
    expect(DECISION_LABELS.dismissed).toEqual({ action: 'Not for me', state: 'Not for me' })
    expect(Object.isFrozen(DECISION_LABELS) && Object.isFrozen(DECISION_LABELS.going)).toBe(true)
  })

  it('reads where the user stands, the RSVP before the heart', () => {
    expect(decisionState({ rsvp_status: 'none', liked: false })).toBeNull()
    expect(decisionState({ rsvp_status: 'none', liked: true })).toBe('liked')
    expect(decisionState({ rsvp_status: 'interested', liked: true })).toBe('interested')
    expect(decisionState({ rsvp_status: 'going', liked: true })).toBe('going')
    const dismissed = { rsvp_status: 'none', liked: false, dismissed: { rsvp_status: 'going', liked: true } }
    expect(decisionState(dismissed)).toBe('dismissed')
    expect(decisionState(null)).toBeNull()
  })
})

describe('a series of short sessions listed as one span', () => {
  // Gallery talks merged by the extractor: Thu Nov 19 12:30 to Wed Dec 2 13:00.
  const talks = { start_time: at(11, 19, 12, 30), end_time: at(12, 2, 13), tags: ['multi-day', 'exhibition'] }
  const before = new Date(2026, 10, 18, 9)

  it('is one session with more dates, not a two-week event', () => {
    const span = eventSpan(talks)
    expect(span.series).toBe(true)
    expect(span.multiDay).toBe(false)
    expect(span.days).toBe(1)
    expect(span.end.getTime() - span.start.getTime()).toBe(30 * 60_000)
    expect(dayKey(span.until)).toBe('2026-12-02')
    expect(isMultiDay(talks)).toBe(false)
    expect(isRecurring(talks)).toBe(true)
  })

  it('reads as its first session, then its last date', () => {
    expect(formatWhen(talks, before)).toMatch(/^(Thu Nov 19|Thu 19 Nov) · .*–/)
    expect(formatWhen(talks, before)).not.toMatch(/Multi|weeks/)
    expect(formatWhenLong(talks, before).sub).toMatch(/ · more dates until (Wed Dec 2|Wed 2 Dec)$/)
    expect(calendarHours(talks)).toBe(0.5) // the calendar gets the one session
    // Once that session is over, the next date is not known: only the last one is.
    const after = new Date(2026, 10, 19, 15)
    expect(formatWhen(talks, after)).toMatch(/^More dates until (Wed Dec 2|Wed 2 Dec)$/)
    expect(whenShort(talks, after)).toMatch(/^Until (Wed Dec 2|Wed 2 Dec)$/)
    expect(underWay(talks, after)).toBe(null)
  })

  it('keeps real spans multi-day: open hours, whole days, all-day runs, long sessions', () => {
    expect(eventSpan({ start_time: at(11, 18, 10), end_time: at(12, 17, 17) }).multiDay).toBe(true) // open 10 to 5
    expect(eventSpan({ start_time: at(11, 18, 10), end_time: at(12, 17, 10) }).multiDay).toBe(true) // whole days
    expect(eventSpan({ start_time: at(11, 18), end_time: at(11, 23), tags: ['all-day'] }).multiDay).toBe(true)
    expect(eventSpan({ start_time: at(12, 3, 9), end_time: at(12, 4, 11) }).multiDay).toBe(true) // a 2-day conference
    expect(isRecurring({ start_time: at(11, 18, 10), end_time: at(12, 17, 17) })).toBe(false)
    expect(isRecurring({ start_time: at(11, 18, 8), tags: ['recurring'] })).toBe(true)
  })
})

describe('an event under way', () => {
  const show = { start_time: at(11, 18, 17, 30), end_time: at(11, 18, 20, 30) }
  const minutes = (m) => new Date(new Date(show.start_time).getTime() + m * 60_000)
  const endsAt = clockTime(new Date(show.end_time))

  it('says nothing before it starts', () => {
    expect(underWay(show, minutes(-5))).toBe(null)
    expect(isUnderWay(show, minutes(-5))).toBe(false)
  })

  it('says how long ago it started, and until when', () => {
    expect(underWay(show, minutes(4))).toMatch(/^Just started/)
    expect(underWay(show, minutes(25))).toMatch(/^Started 25 min ago/)
    expect(underWay(show, minutes(130))).toMatch(/^Started 2h ago/)
    expect(underWay(show, minutes(130))).toBe(`Started 2h ago · until ${endsAt}`)
    expect(underWay({ start_time: show.start_time }, minutes(70))).toBe('Started 1h ago') // no end known
    expect(isUnderWay(show, minutes(25))).toBe(true)
  })

  it('says Happening now for a day or a span that is on, and Ended after', () => {
    const now = new Date(2026, 10, 18, 15)
    expect(underWay({ start_time: at(11, 18), end_time: at(11, 19), tags: ['all-day'] }, now)).toBe('Happening now')
    expect(underWay({ start_time: at(11, 10, 10), end_time: at(12, 17, 17) }, now)).toBe('Happening now')
    expect(underWay(show, minutes(200))).toBe('Ended')
    expect(isUnderWay(show, minutes(200))).toBe(false)
  })
})
