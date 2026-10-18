// The edit form's conversions, and the diff that becomes the override set.
import { describe, expect, it } from 'vitest'
import {
  FIELDS, differs, formFromEvent, fromInput, manualEventFromForm, overridesFromForm, toLocalInput,
} from './eventFields.js'

const field = (name) => FIELDS.find((f) => f.name === name)

// An AdminEvent with no overrides: effective values are the scraped ones.
const event = {
  id: 1,
  title: 'Scraped title',
  description: 'Text',
  category: 'career',
  start_time: '2026-10-14T11:00:00-04:00',
  end_time: '2026-10-14T15:00:00-04:00',
  location_name: 'Ballroom',
  location_address: null,
  location_lat: 42.3736,
  location_lng: -71.119,
  image_url: null,
  rsvp_url: 'https://x.edu/r',
  source_url: 'https://x.edu/e',
  overrides: {},
  scraped: {},
}

describe('time inputs', () => {
  it('round-trips an instant through the viewer zone', () => {
    const local = toLocalInput('2026-10-14T11:00:00-04:00')
    expect(local).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/)
    const back = fromInput(field('start_time'), local)
    expect(back).toMatch(/Z$/)
    expect(new Date(back).getTime()).toBe(new Date('2026-10-14T11:00:00-04:00').getTime())
  })

  it('keeps seconds only when there are some', () => {
    expect(toLocalInput('2026-10-14T11:00:30Z')).toMatch(/:30$/)
    expect(toLocalInput('2026-10-14T11:00:00Z')).not.toMatch(/:00:00$/)
  })

  it('turns an empty input into null and leaves nonsense for the backend to refuse', () => {
    expect(fromInput(field('end_time'), '')).toBeNull()
    expect(fromInput(field('end_time'), 'soon')).toBe('soon')
  })
})

describe('differs', () => {
  it('compares times as instants, not strings', () => {
    expect(differs(field('start_time'), '2026-10-14T15:00:00Z', '2026-10-14T11:00:00-04:00')).toBe(false)
    expect(differs(field('start_time'), '2026-10-14T15:01:00Z', '2026-10-14T11:00:00-04:00')).toBe(true)
  })

  it('compares numbers as numbers, and null with undefined as the same', () => {
    expect(differs(field('location_lat'), 42.5, '42.5')).toBe(false)
    expect(differs(field('location_lat'), null, undefined)).toBe(false)
    expect(differs(field('location_lat'), null, 0)).toBe(true)
  })
})

describe('overridesFromForm', () => {
  it('is empty when the form matches the scraped values', () => {
    expect(overridesFromForm(event, formFromEvent(event))).toEqual({})
  })

  it('holds only the changed fields: null for a cleared one, nothing for one that was already empty', () => {
    const form = { ...formFromEvent(event), title: 'New title', end_time: '', location_address: '', location_lat: '42.3736' }
    expect(overridesFromForm(event, form)).toEqual({ title: 'New title', end_time: null })
  })

  it('compares with the scraped value behind an override, so typing it back drops the override', () => {
    const edited = { ...event, title: 'Edited', overrides: { title: 'Edited' }, scraped: { title: 'Scraped title' } }
    expect(overridesFromForm(edited, formFromEvent(edited))).toEqual({ title: 'Edited' })
    expect(overridesFromForm(edited, { ...formFromEvent(edited), title: 'Scraped title' })).toEqual({})
  })

  it('sends nothing for a cleared field whose scraped value was already null', () => {
    const edited = {
      ...event,
      image_url: 'https://x.edu/i.png',
      overrides: { image_url: 'https://x.edu/i.png' },
      scraped: { image_url: null },
    }
    expect(overridesFromForm(edited, { ...formFromEvent(edited), image_url: '' })).toEqual({})
  })
})

describe('manualEventFromForm', () => {
  it('sends only the filled-in fields, trimmed, with numbers and instants converted', () => {
    const body = manualEventFromForm({
      title: ' Talk ',
      start_time: '2026-12-01T18:00',
      source_url: 'https://x.edu/e',
      location_lat: '42.1',
      description: '',
    })
    expect(body).toEqual({
      title: 'Talk',
      start_time: new Date('2026-12-01T18:00').toISOString(),
      source_url: 'https://x.edu/e',
      location_lat: 42.1,
    })
  })
})
