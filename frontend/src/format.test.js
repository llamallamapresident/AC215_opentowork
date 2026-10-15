import { describe, expect, it } from 'vitest'
import { calendarUrl, formatTimeRange, hostOf, initials, mapsUrl, prettySourceId, prettyTag } from './format.js'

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
      calendarUrl({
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
    const url = new URL(calendarUrl({ title: 'Talk', start_time: '2026-10-14T11:00:00-04:00', end_time: null }))
    expect(url.searchParams.get('dates')).toBe('20261014T150000Z/20261014T160000Z')
  })

  it('encodes the place for Google Maps', () => {
    expect(mapsUrl('Hall B, 1 Oxford St')).toContain('Hall%20B%2C%201%20Oxford%20St')
  })
})
