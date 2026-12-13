// The event panel's overlay when ?event= names an event the page's list does not hold:
// it says so, and offers Catalog (which looks in every upcoming event), except on Catalog
// itself, whose map view opens the same overlay and where the link would only reload.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'

// The panel's mini-map is Leaflet's; nothing here shows a place.
vi.mock('./components/PlaceMap.jsx', () => ({ default: () => null, hasCoordinates: () => false }))

const { default: EventPanel } = await import('./components/EventPanel.jsx')

globalThis.IS_REACT_ACT_ENVIRONMENT = true

let root = null
let container = null

async function renderAt(path, event = null, variant = 'overlay') {
  const panel = h(EventPanel, { event, variant, open: true, onChange: () => {}, onClose: () => {} })
  const router = createMemoryRouter(
    [{ path: '/social', element: panel }, { path: '/catalog', element: panel }],
    { initialEntries: [path] },
  )
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => root.render(h(RouterProvider, { router })))
}

afterEach(async () => {
  await act(async () => root?.unmount())
  container?.remove()
  root = null
  container = null
  document.body.innerHTML = ''
})

const catalogLink = () => [...document.querySelectorAll('a')].find((a) => a.textContent === 'Look for it in Catalog')

describe('the overlay for an event the page does not hold', () => {
  it('says so and offers Catalog from another page', async () => {
    await renderAt('/social?event=42')
    expect(document.body.textContent).toContain("This event isn't in the list anymore.")
    expect(catalogLink()?.getAttribute('href')).toBe('/catalog?event=42')
  })

  it('does not offer Catalog on Catalog itself', async () => {
    await renderAt('/catalog?view=map&event=42')
    expect(document.body.textContent).toContain("This event isn't in the list anymore.")
    expect(catalogLink()).toBeUndefined()
  })
})

describe("the panel's decisions", () => {
  const event = {
    id: 7, title: 'Midday Organ Recital', source_id: 'harvard_art_museums', category: 'arts',
    start_time: new Date(Date.now() + 86_400_000).toISOString(), rsvp_status: 'none', liked: false, tags: [],
  }

  it("draws I'll go in its one look (btn-go), pressed and solid once going", async () => {
    await renderAt('/social?event=7', event)
    const go = [...document.querySelectorAll('.decision-buttons .btn')].find((b) => b.textContent.includes("I'll go"))
    expect(go.className.split(' ')).toContain('btn-go')
    expect(go.getAttribute('aria-pressed')).toBe('false')
    await act(async () => root.unmount())
    container.remove()
    await renderAt('/social?event=7', { ...event, rsvp_status: 'going' })
    const going = document.querySelector('.decision-buttons .btn-go')
    expect(going.className.split(' ')).toContain('on')
    expect(going.textContent).toContain('Going')
  })

  it('names the decision buttons as a group, with no "Your call" heading', async () => {
    await renderAt('/social?event=7', event)
    const box = document.querySelector('.decision-box')
    expect(box.getAttribute('role')).toBe('group')
    expect(box.getAttribute('aria-label')).toBe('Your plans for this event')
    expect(document.body.textContent).not.toContain('Your call')
  })

  it("keeps a quick bar (I'll go, Maybe, the heart) in the sheet, out of the way while the decision buttons are on screen", async () => {
    await renderAt('/social?event=7', event)
    const bar = document.querySelector('.panel-quick')
    expect(bar).not.toBeNull()
    expect(bar.querySelectorAll('button')).toHaveLength(3)
    expect(bar.querySelector('.btn-go')).not.toBeNull()
    // No IntersectionObserver here: the decision buttons count as in view, so the bar stands aside.
    expect(bar.className).toContain('panel-quick-away')
    expect(bar.getAttribute('aria-hidden')).toBe('true')
  })

  it('puts every decision in one row: I\'ll go, Maybe, the heart, and Not for me as a quiet link', async () => {
    await renderAt('/social?event=7', event)
    const row = document.querySelector('.decision-buttons')
    const names = [...row.querySelectorAll('button')].map((b) => b.getAttribute('aria-label') || b.textContent.trim())
    expect(names).toEqual(["I'll go", 'Maybe', 'Interested', 'Not for me'])
    expect(row.querySelector('.not-for-me-link').title).toBe('Hide it and see fewer like it')
  })

  it('reads top down: the decisions before About, and About before who is going', async () => {
    const full = { ...event, description: 'Bach and Buxtehude.', going_count: 3, source_url: 'https://example.edu/organ' }
    await renderAt('/social?event=7', full)
    const content = document.querySelector('.panel-content')
    const at = (el) => [...content.querySelectorAll('*')].indexOf(el)
    const about = [...content.querySelectorAll('h3')].find((h3) => h3.textContent === 'About')
    const going = [...content.querySelectorAll('.fact-main')].find((el) => el.textContent.includes('going'))
    expect(at(content.querySelector('.decision-box'))).toBeLessThan(at(about))
    expect(at(about)).toBeLessThan(at(going))
    // No banner over the title, and the listing is one line, not a card.
    expect(content.querySelector('.art-banner')).toBeNull()
    expect(text(content.querySelector('.panel-source'))).toContain('Listed by')
  })

  it("keeps Copy link and the three calendars in the bar's ⋯ menu, beside Event page", async () => {
    await renderAt('/social?event=7', { ...event, source_url: 'https://example.edu/organ' })
    const bar = document.querySelector('.panel-bar')
    expect([...bar.querySelectorAll('a')].map((a) => a.textContent)).toEqual(['Event page ↗'])
    expect(document.body.textContent).not.toContain('Add to calendar')
    await act(async () => bar.querySelector('button[aria-label="Share or add to calendar"]').click())
    const menu = document.querySelector('.panel-menu')
    // (The Google Calendar icon draws its "31" as text, so compare on what each item ends with.)
    const items = [...menu.querySelectorAll('.menu-item')].map(text)
    const words = ['Copy link', 'Google Calendar', 'Outlook', 'Apple / iOS (.ics)']
    expect(items).toHaveLength(words.length)
    words.forEach((word, i) => expect(items[i].endsWith(word)).toBe(true))
  })
})

const text = (el) => el.textContent.replace(/\s+/g, ' ').trim()
