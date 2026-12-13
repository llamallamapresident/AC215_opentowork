// Catalog's rows (components/EventTile.jsx tileWhen) and its quick chips
// (components/catalog/QuickChips.jsx): what each says, rendered into jsdom where needed.
import { afterEach, describe, expect, it } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import { tileWhen } from './components/EventTile.jsx'
import QuickChips from './components/catalog/QuickChips.jsx'
import { DEFAULT_FILTERS } from './filters.js'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const NOW = new Date(2026, 11, 12, 9, 0) // Sat Dec 12 2026, 9 AM
const at = (day, hour, minute = 0) => new Date(2026, 11, day, hour, minute).toISOString()

// Times are written with a narrow no-break space before AM/PM: compare on plain spaces.
const plain = (s) => s.replace(/\s/g, ' ')

describe('a row’s date line (tileWhen)', () => {
  const talk = { id: 1, title: 'Talk', start_time: at(15, 16), end_time: at(15, 17), tags: [] }

  it('says only the time under a day header, which already names the day', () => {
    expect(plain(tileWhen(talk, true, NOW))).toBe('4–5 PM')
  })

  it('keeps the day where there is no day header (For you, a search)', () => {
    expect(plain(tileWhen(talk, false, NOW))).toBe('Tue Dec 15 · 4–5 PM')
  })

  it('keeps the whole line of a multi-day event, which says more than its first day', () => {
    const fair = { id: 2, title: 'Fair', start_time: at(14, 10), end_time: at(17, 16), tags: [] }
    expect(tileWhen(fair, true, NOW)).toBe(tileWhen(fair, false, NOW))
    expect(tileWhen(fair, true, NOW)).toContain('–')
  })
})

describe('the quick chips', () => {
  let root = null
  let container = null
  afterEach(async () => {
    await act(async () => root?.unmount())
    container?.remove()
    root = null
  })

  async function chips(filters, personalized = true) {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    await act(async () => root.render(h(QuickChips, { filters, personalized, onChange: () => {} })))
    return [...container.querySelectorAll('button')].map((b) => b.textContent)
  }

  it('offers the five that have no other home: In person and Evenings are in the filter sheet', async () => {
    expect(await chips({ ...DEFAULT_FILTERS })).toEqual(['Top picks', 'Free', 'Food provided', 'This weekend', 'Saved'])
  })

  it('shows In person and Evenings while they are on, so they come off in one tap', async () => {
    const on = await chips({ ...DEFAULT_FILTERS, format: ['in-person'], time: ['evening'] })
    expect(on).toEqual(['Top picks', 'Free', 'Food provided', 'In person', 'Evenings', 'This weekend', 'Saved'])
  })
})
