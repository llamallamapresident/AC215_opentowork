// Chat's event cards (components/chat/ChatCard.jsx): what a row and the single pick show.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import ChatCard from './components/chat/ChatCard.jsx'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const start = new Date(2026, 11, 19, 12, 0)
const event = {
  id: 7, title: 'International Food Festival', category: 'social', tags: [],
  start_time: start.toISOString(), end_time: null, location_name: 'Union Plaza',
  liked: false, rsvp_status: null, friends_going: [],
}

let root = null
let container = null
afterEach(async () => {
  await act(async () => root?.unmount())
  container?.remove()
  root = null
})

async function card(props) {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => root.render(h(MemoryRouter, null, h(ChatCard, { pick: { event, via: 'taste' }, onOpen: () => {}, ...props }))))
  return container
}

const text = (el) => el.textContent.replace(/\s+/g, ' ').trim()

describe('a chat row (two to six picks)', () => {
  it('shows a date tile, one plain line for when and where, and no icon in place of words', async () => {
    const view = await card({ variant: 'card' })
    const tile = view.querySelector('.chat-date')
    expect(tile.getAttribute('aria-hidden')).toBe('true')
    expect(tile.querySelector('.chat-date-month').textContent).toBe(start.toLocaleDateString(undefined, { month: 'short' }).toUpperCase())
    expect(tile.querySelector('.chat-date-day').textContent).toBe('19')
    expect(text(view.querySelector('.chat-card-line'))).toMatch(/12\sPM · Union Plaza$/)
    // The only icons left are the heart's (and I'll go's when it opens a sign-up page).
    expect(view.querySelectorAll('.chat-card-body svg')).toHaveLength(0)
    expect(view.querySelector('.chat-details')).toBeNull()
    expect(view.querySelector('.chat-card-art')).toBeNull()
  })

  it('opens the details from the title, which covers the row', async () => {
    const onOpen = vi.fn()
    const view = await card({ variant: 'card', onOpen })
    await act(async () => view.querySelector('.chat-card-open').click())
    expect(onOpen).toHaveBeenCalledWith(7)
  })

  it('marks Maybe in the line over the title; Going is said by its own button', async () => {
    let view = await card({ variant: 'card', pick: { event: { ...event, rsvp_status: 'interested' }, via: 'taste' } })
    expect(view.querySelector('.chat-card-eyebrow .state-pill')).not.toBeNull()
    await act(async () => root.unmount())
    root = null
    view = await card({ variant: 'card', pick: { event: { ...event, rsvp_status: 'going' }, via: 'taste' } })
    expect(view.querySelector('.chat-card-eyebrow .state-pill')).toBeNull()
    expect(text(view.querySelector('.chat-go'))).toBe('Going')
  })
})

describe('the single pick (hero)', () => {
  it('keeps its art and a labelled Details button', async () => {
    const onOpen = vi.fn()
    const view = await card({ variant: 'hero', onOpen })
    expect(view.querySelector('.chat-card-art')).not.toBeNull()
    expect(view.querySelector('.chat-date')).toBeNull()
    const details = view.querySelector('.chat-details')
    expect(text(details)).toBe('Details')
    await act(async () => details.click())
    expect(onOpen).toHaveBeenCalledWith(7)
  })
})
