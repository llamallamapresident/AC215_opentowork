// notify.js and components/NotificationSettings.jsx: the daily email's switch and linking
// WhatsApp, rendered into jsdom with the API faked.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import api from './api.js'
import { ApiError } from './errors.js'
import { LINK_POLL_MS, chatLink, countdown, prettyNumber, secondsLeft, whatsappState, withChange } from './notify.js'
import NotificationSettings from './components/NotificationSettings.jsx'

vi.mock('./api.js', () => ({
  default: { getNotifications: vi.fn(), putNotifications: vi.fn(), makeWhatsAppLink: vi.fn(), unlinkWhatsApp: vi.fn() },
}))

const settings = (over = {}, wa = {}) => ({
  email: 'maya@college.edu', email_digest: false, email_available: true,
  whatsapp: { available: true, linked: false, number: null, reminders: false, linked_at: null,
              business_number: '+15550001111', ...wa },
  ...over,
})

describe('the rules', () => {
  it('names the WhatsApp state', () => {
    expect(whatsappState(settings({}, { available: false }))).toBe('unavailable')
    expect(whatsappState(settings())).toBe('unlinked')
    expect(whatsappState(settings({}, { linked: true }))).toBe('linked')
    // A phone linked before WhatsApp was switched off still shows, so it can be disconnected.
    expect(whatsappState(settings({}, { available: false, linked: true }))).toBe('linked')
    expect(whatsappState(null)).toBe('unavailable')
  })

  it('counts down a code', () => {
    const now = Date.parse('2026-11-28T12:00:00Z')
    expect(secondsLeft('2026-11-28T12:09:41Z', now)).toBe(581)
    expect(secondsLeft('2026-11-28T11:59:00Z', now)).toBe(0)
    expect(secondsLeft('nonsense', now)).toBe(0)
    expect(countdown(581)).toBe('9:41')
    expect(countdown(5)).toBe('0:05')
  })

  it('writes the number and the chat link', () => {
    expect(chatLink('+1 (555) 000-1111')).toBe('https://wa.me/15550001111')
    expect(chatLink(null)).toBeNull()
    expect(prettyNumber('+15550001111')).toBe('+1 555 000 1111')
    expect(prettyNumber('+447700900123')).toBe('+447700900123')
  })

  it('applies a change without touching the rest', () => {
    const before = settings()
    const after = withChange(before, { whatsapp_reminders: true })
    expect(after.whatsapp.reminders).toBe(true)
    expect(before.whatsapp.reminders).toBe(false)
    expect(withChange(before, { email_digest: true }).email_digest).toBe(true)
  })
})

describe('the Notifications card', () => {
  const mounted = []
  async function render() {
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)
    await act(async () => root.render(h(NotificationSettings)))
    mounted.push({ root, container })
    await flush()
    return container
  }
  const flush = (ms = 0) => act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
  const text = (el) => el.textContent.replace(/\s+/g, ' ').trim()
  const button = (scope, name) => [...scope.querySelectorAll('button')].find((b) => text(b).startsWith(name))
  const click = (el) => act(async () => el.click())

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
    vi.setSystemTime(new Date('2026-11-28T12:00:00Z'))
    for (const fn of Object.values(api)) fn.mockReset()
  })
  afterEach(() => {
    while (mounted.length) {
      const { root, container } = mounted.pop()
      act(() => root.unmount())
      container.remove()
    }
    vi.useRealTimers()
  })

  it('turns the daily email on, and puts the switch back when the save fails', async () => {
    api.getNotifications.mockResolvedValue(settings())
    api.putNotifications.mockResolvedValue(settings({ email_digest: true }))
    const view = await render()
    const email = view.querySelector('#notify-email-switch')
    expect(email.checked).toBe(false)
    expect(email.getAttribute('role')).toBe('switch')
    expect(email.getAttribute('aria-labelledby')).toBe('notify-email-title')
    expect(text(view)).toContain('maya@college.edu')
    await click(email)
    await flush()
    expect(api.putNotifications).toHaveBeenCalledWith({ email_digest: true })
    expect(view.querySelector('#notify-email-switch').checked).toBe(true)

    api.putNotifications.mockRejectedValue(new ApiError(500, 'boom'))
    await click(view.querySelector('#notify-email-switch'))
    await flush()
    expect(view.querySelector('#notify-email-switch').checked).toBe(true)
    expect(view.querySelector('[role="alert"]').textContent).toMatch(/couldn't save that/)
  })

  it('links WhatsApp: a code, then waits for the phone, then shows it connected', async () => {
    api.getNotifications.mockResolvedValue(settings())
    api.makeWhatsAppLink.mockResolvedValue({
      code: 'K7M2QX', link: 'https://wa.me/15550001111?text=LINK%20K7M2QX',
      expires_at: '2026-11-28T12:10:00Z', business_number: '+15550001111',
    })
    const view = await render()
    await click(button(view, 'Connect'))
    await flush()
    expect(text(view)).toContain('LINK K7M2QX')
    expect(text(view)).toContain('+1 555 000 1111')
    const open = [...view.querySelectorAll('a')].find((a) => text(a).startsWith('Open WhatsApp'))
    expect(open.getAttribute('href')).toBe('https://wa.me/15550001111?text=LINK%20K7M2QX')
    expect(text(view)).toContain('The code works for 10:00 more')

    // Still waiting at the first poll, linked at the second.
    await flush(LINK_POLL_MS)
    expect(text(view)).toContain('LINK K7M2QX')
    api.getNotifications.mockResolvedValue(settings({}, { linked: true, number: '•••• 0123', reminders: true }))
    await flush(LINK_POLL_MS)
    expect(text(view)).not.toContain('LINK K7M2QX')
    expect(text(view)).toContain("Connected")
    expect(text(view)).toContain('ending 0123')
    expect(view.querySelector('#notify-remind-switch').checked).toBe(true)
    const calls = api.getNotifications.mock.calls.length
    await flush(LINK_POLL_MS * 3)
    expect(api.getNotifications.mock.calls.length).toBe(calls) // no more polling once linked
  })

  it('offers a new code once one expires', async () => {
    api.getNotifications.mockResolvedValue(settings())
    api.makeWhatsAppLink.mockResolvedValue({
      code: 'AAAAAA', link: 'https://wa.me/1?text=x', expires_at: '2026-11-28T12:00:05Z', business_number: '+1',
    })
    const view = await render()
    await click(button(view, 'Connect'))
    await flush(6000)
    expect(text(view)).toContain('That code expired.')
    await click(button(view, 'Get a new code'))
    expect(api.makeWhatsAppLink).toHaveBeenCalledTimes(2)
  })

  it('turns reminders off and disconnects after asking', async () => {
    api.getNotifications.mockResolvedValue(settings({}, { linked: true, number: '•••• 0123', reminders: true }))
    api.putNotifications.mockResolvedValue(settings({}, { linked: true, number: '•••• 0123', reminders: false }))
    const view = await render()
    expect([...view.querySelectorAll('a')].find((a) => text(a).startsWith('Open chat')).getAttribute('href'))
      .toBe('https://wa.me/15550001111')
    await click(view.querySelector('#notify-remind-switch'))
    await flush()
    expect(api.putNotifications).toHaveBeenCalledWith({ whatsapp_reminders: false })

    await click(button(view, 'Disconnect WhatsApp'))
    expect(api.unlinkWhatsApp).not.toHaveBeenCalled()
    api.unlinkWhatsApp.mockResolvedValue(null)
    api.getNotifications.mockResolvedValue(settings())
    await click(button(view, 'Disconnect'))
    await flush()
    expect(api.unlinkWhatsApp).toHaveBeenCalledTimes(1)
    expect(button(view, 'Connect')).toBeTruthy()
  })

  it('says when WhatsApp is not set up, and offers no button', async () => {
    api.getNotifications.mockResolvedValue(settings({}, { available: false, business_number: null }))
    const view = await render()
    expect(text(view)).toContain('Not set up on this Yardbird yet')
    expect(button(view, 'Connect')).toBeUndefined()
  })

  it('says when the settings could not load, and tries again', async () => {
    api.getNotifications.mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValue(settings())
    const view = await render()
    expect(view.querySelector('[role="alert"]').textContent).toMatch(/couldn't reach Yardbird/)
    await click(button(view, 'Try again'))
    await flush()
    expect(view.querySelector('#notify-email-switch')).not.toBeNull()
  })
})
