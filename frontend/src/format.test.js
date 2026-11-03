import { describe, expect, it } from 'vitest'
import {
  dayKey,
  eventPlace,
  eventSpan,
  formatDuration,
  formatTimeRange,
  formatWhen,
  formatRange,
  formatWhenLong,
  googleCalendarUrl,
  groupByDay,
  hostOf,
  icsContent,
  icsFileName,
  initials,
  isMultiDay,
  jumpTarget,
  monthGrid,
  mapsUrl,
  outlookCalendarUrl,
  prettySourceId,
  prettyTag,
  runsOn,
  splitByRunning,
  relativeDay, compactTimeRange, deckWhen,
} from './format.js'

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

  it('takes up to two initials and skips punctuation', () => {
    expect(initials('Fall Career Fair: Tech & Engineering')).toBe('FC')
    expect(initials('& Friends')).toBe('F')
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
    expect(relativeDay(at(11, 13, 18), now)).toMatch(/^Fri, (Nov 13|13 Nov)$/) // the viewer's locale orders it
    expect(relativeDay(new Date(2027, 0, 8, 18).toISOString(), now)).toMatch(/2027/)
  })

  it('keeps the time short', () => {
    const h12 = { hour12: true }
    expect(compactTimeRange(at(11, 13, 12), at(11, 13, 13), h12)).toBe('12–1 PM')
    expect(compactTimeRange(at(11, 13, 19, 30), at(11, 13, 21), h12)).toBe('7:30–9 PM')
    expect(compactTimeRange(at(11, 13, 9), at(11, 13, 14), h12)).toBe('9 AM–2 PM')
    expect(compactTimeRange(at(11, 13, 19), null, h12)).toBe('7 PM')
    expect(compactTimeRange(at(11, 13, 14), at(11, 13, 16), { hour12: false })).toBe('14:00–16:00')
  })

  it('builds the tile and the line', () => {
    const when = deckWhen({ start_time: at(11, 13, 12), end_time: at(11, 13, 13) }, now, { hour12: true })
    expect(when.tile).toEqual({ month: 'NOV', day: 13 })
    expect(when.line).toMatch(/^Fri, .*13.* · 12–1 PM$/)
    const allDay = { start_time: at(11, 4), end_time: at(11, 5), tags: ['all-day'] }
    expect(deckWhen(allDay, now).line).toBe('Tomorrow · All day')
  })
})
