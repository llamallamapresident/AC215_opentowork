// The app shell: the five destinations, the phone tab bar and when it steps aside, the
// request badge, the Settings menu, Back to top, the tab's title, where sign-in returns
// to, and what a failed sign-in says (shell.js, components/Layout.jsx).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createElement as h } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import {
  DESTINATIONS, PHONE_QUERY, authError, backToTopMode, badgeText, documentTitle, isTextField, returnPath, routeTitle,
} from './shell.js'

const api = vi.hoisted(() => ({ getMe: vi.fn() }))
vi.mock('./api.js', () => ({ default: api, USE_MOCK: false }))
// The daily picks are fe-chat's; the shell only mounts them.
vi.mock('./components/DailyPicks.jsx', () => ({ DailyPicksGate: () => null }))

describe('shell helpers', () => {
  it('has five destinations, Saved last, none under a backend prefix the Ingress takes', () => {
    expect(DESTINATIONS.map((d) => d.label)).toEqual(['Discover', 'Catalog', 'Social', 'Chat', 'Saved'])
    expect(DESTINATIONS.at(-1)).toMatchObject({ to: '/saved', icon: 'bookmark' })
    const backend = ['auth', 'feed', 'events', 'me', 'admin', 'tags', 'health', 'signals', 'ask', 'friends', 'users']
    for (const { to } of DESTINATIONS) expect(backend).not.toContain(to.split('/')[1])
  })

  it('knows the fields that bring up a keyboard', () => {
    const make = (html) => {
      const box = document.createElement('div')
      box.innerHTML = html
      return box.firstElementChild
    }
    expect(isTextField(make('<input>'))).toBe(true)
    expect(isTextField(make('<input type="search">'))).toBe(true)
    expect(isTextField(make('<input type="email">'))).toBe(true)
    expect(isTextField(make('<textarea></textarea>'))).toBe(true)
    expect(isTextField(make('<input type="checkbox">'))).toBe(false)
    expect(isTextField(make('<input type="radio">'))).toBe(false)
    expect(isTextField(make('<input readonly>'))).toBe(false)
    expect(isTextField(make('<input disabled>'))).toBe(false)
    expect(isTextField(make('<button>Go</button>'))).toBe(false)
    expect(isTextField(make('<select><option>a</option></select>'))).toBe(false)
    const editable = make('<div contenteditable="true"></div>')
    // jsdom does not compute isContentEditable; a browser does.
    Object.defineProperty(editable, 'isContentEditable', { value: true })
    expect(isTextField(editable)).toBe(true)
    expect(isTextField(null)).toBe(false)
    expect(isTextField(document.body)).toBe(false)
  })

  it('says Back to today on Catalog by date, Back to top elsewhere, nothing on Chat or the map', () => {
    expect(backToTopMode('/catalog', '')).toBe('today')
    expect(backToTopMode('/catalog', '?sort=date&when=week')).toBe('today')
    expect(backToTopMode('/catalog', '?sort=match')).toBe('top')
    expect(backToTopMode('/catalog', '?view=map')).toBeNull()
    expect(backToTopMode('/catalog', '?view=list')).toBe('today')
    expect(backToTopMode('/chat', '')).toBeNull()
    expect(backToTopMode('/social', '?sort=date')).toBe('top')
    expect(backToTopMode('/saved', '?show=going')).toBe('top')
    expect(backToTopMode('/', '')).toBeNull()
    expect(backToTopMode('/profile', '')).toBe('top')
  })

  it('names the tab after the deepest route that has a title', () => {
    expect(documentTitle('Catalog')).toBe('Catalog · Yardbird')
    expect(documentTitle(null)).toBe('Yardbird')
    const catalog = { handle: { title: (params) => (params.get('view') === 'map' ? 'Map' : 'Catalog') } }
    expect(routeTitle([{ handle: undefined }, catalog], '?view=map')).toBe('Map')
    expect(routeTitle([{ handle: undefined }, catalog], '')).toBe('Catalog')
    expect(routeTitle([{ handle: { title: 'Admin' } }, { handle: undefined }])).toBe('Admin')
    expect(routeTitle([])).toBeNull()
  })

  it('returns from sign-in to the page that sent the user there, query and hash included', () => {
    expect(returnPath({ pathname: '/catalog', search: '?view=map&when=any', hash: '#pins' })).toBe('/catalog?view=map&when=any#pins')
    expect(returnPath({ pathname: '/social', search: '', hash: '' })).toBe('/social')
    expect(returnPath(undefined)).toBe('/')
    expect(returnPath({ pathname: '//evil.example/x' })).toBe('/')
    expect(returnPath({ pathname: '/login', search: '?x=1' })).toBe('/')
  })

  it('says what went wrong with a sign-in in plain words, never the backend’s', () => {
    const reserved = [{ loc: ['body', 'email'], msg: 'value is not a valid email address: The part after the @-sign is a special-use or reserved name' }]
    expect(authError({ status: 422, detail: reserved })).toMatch(/^That email address doesn't look right/)
    expect(authError({ status: 422, detail: [{ loc: ['body', 'username'], msg: 'Value error, that username is reserved' }] })).toMatch(/^That username is reserved/)
    expect(authError({ status: 422, detail: [{ loc: ['body', 'password'], msg: 'too short' }] })).toBe('Passwords need at least 8 characters.')
    expect(authError({ status: 401, detail: 'Invalid email or password' })).toMatch(/^That email and password don't match/)
    expect(authError({ status: 409, detail: 'That username is taken' })).toBe('That username is taken. Try another one.')
    expect(authError({ status: 409, detail: 'An account with this email already exists' })).toMatch(/^There's already an account/)
    expect(authError(new TypeError('Failed to fetch'))).toMatch(/^Couldn't reach Yardbird/)
    expect(authError({ status: 500, detail: 'Traceback…' })).toBe('Something went wrong on our side. Try again in a moment.')
  })

  it('caps the badge at 9+ and shows none for zero', () => {
    expect(badgeText(0)).toBeNull()
    expect(badgeText(null)).toBeNull()
    expect(badgeText(3)).toBe('3')
    expect(badgeText(12)).toBe('9+')
  })
})

// --- The Layout ----------------------------------------------------------------------

globalThis.IS_REACT_ACT_ENVIRONMENT = true
const views = []
const wait = (ms = 0) => act(() => new Promise((resolve) => setTimeout(resolve, ms)))
const text = (el) => el.textContent.replace(/\s+/g, ' ').trim()

/** window.matchMedia answering `phone` for the phone query (jsdom has none). */
function screen(phone) {
  window.matchMedia = (query) => ({
    matches: query === PHONE_QUERY ? phone : false,
    media: query,
    addEventListener() {},
    removeEventListener() {},
  })
}

async function renderShell(path = '/') {
  const [{ AuthProvider }, { default: Layout }] = await Promise.all([import('./AuthContext.jsx'), import('./components/Layout.jsx')])
  const page = (name) => h('div', null, h('h1', null, name), h('input', { 'aria-label': 'Search' }))
  const router = createMemoryRouter(
    [{ element: h(Layout), children: ['/', '/catalog', '/social', '/chat', '/saved', '/profile', '/manage'].map((p) => ({ path: p, element: page(p) })) }],
    { initialEntries: [path] },
  )
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container)
  await act(async () => root.render(h(AuthProvider, null, h(RouterProvider, { router }))))
  await wait(10)
  views.push({ root, container })
  return { container, router }
}

describe('Layout', () => {
  beforeEach(() => {
    localStorage.setItem('yardbird.token', 'token')
    localStorage.setItem('yardbird.email', 'russ@college.edu')
    localStorage.setItem('yardbird.username', 'russ')
    api.getMe.mockResolvedValue({ id: 1, email: 'russ@college.edu', username: 'russ', role: 'user', onboarded: true, incoming_requests: 2 })
  })

  afterEach(async () => {
    while (views.length) {
      const { root, container } = views.pop()
      await act(async () => root.unmount())
      container.remove()
    }
    document.body.innerHTML = ''
    document.documentElement.removeAttribute('data-typing')
    localStorage.clear()
    delete window.matchMedia
    vi.clearAllMocks()
  })

  it('puts the five tabs in the top bar on a wide screen, with one highlight', async () => {
    screen(false)
    const { container } = await renderShell('/catalog')
    const nav = container.querySelector('.topbar nav[aria-label="Main"]')
    expect([...nav.querySelectorAll('a')].map((a) => a.querySelector('.nav-label').textContent)).toEqual(['Discover', 'Catalog', 'Social', 'Chat', 'Saved'])
    expect(container.querySelectorAll('.nav-pill')).toHaveLength(1)
    expect(text(nav.querySelector('a.active'))).toBe('Catalog')
    expect(container.querySelector('.tabbar')).toBeNull()
    // The request badge on Social, and its words for a screen reader.
    const social = [...nav.querySelectorAll('a')].find((a) => a.getAttribute('href') === '/social')
    expect(text(social.querySelector('.shell-badge'))).toBe('2')
    // Its name says the number in words, with no stray space before the comma.
    expect(social.getAttribute('aria-label')).toBe('Social, 2 friend requests')
  })

  it('moves the tabs to a bar at the bottom on a phone, outside the top bar', async () => {
    screen(true)
    const { container } = await renderShell('/social')
    expect(container.querySelector('.topbar nav')).toBeNull()
    const bar = container.querySelector('nav.tabbar')
    expect(bar.closest('.topbar')).toBeNull()
    expect(bar.querySelectorAll('a')).toHaveLength(5)
    expect(bar.querySelector('a[href="/saved"] svg')).not.toBeNull() // the bookmark
    expect(container.querySelectorAll('.nav-pill')).toHaveLength(1)
    expect(bar.querySelector('a.active .nav-label').textContent).toBe('Social')
    expect(text(bar.querySelector('.shell-badge-dot'))).toBe('2')
  })

  it('marks the page while a text field has focus, so the tab bar steps aside', async () => {
    screen(true)
    const { container } = await renderShell('/')
    const input = container.querySelector('main input')
    await act(async () => input.focus())
    await wait(40)
    expect(document.documentElement.hasAttribute('data-typing')).toBe(true)
    await act(async () => input.blur())
    await wait(40)
    expect(document.documentElement.hasAttribute('data-typing')).toBe(false)
  })

  it('opens Settings from the avatar with the handle, the theme, Profile, Notifications and Sign out, and Admin only for admins', async () => {
    screen(false)
    const { container } = await renderShell('/')
    // The button is the account's avatar, the same on every page.
    expect(container.querySelector('.topbar-settings .avatar')).not.toBeNull()
    expect(container.querySelector('.topbar-settings').getAttribute('aria-label')).toBe('Settings')
    await act(async () => container.querySelector('.topbar-settings').click())
    const menu = container.querySelector('.settings-menu')
    // The avatar's initial, then the handle.
    expect(text(menu.querySelector('.menu-account'))).toBe('R@russ')
    expect(menu.querySelector('.menu-account').getAttribute('title')).toBe('russ@college.edu')
    expect(menu.querySelector('[role="radiogroup"][aria-label="Theme"]')).not.toBeNull()
    expect([...menu.querySelectorAll('.menu-item')].map(text)).toEqual(['Profile & preferences', 'Notifications', 'Sign out'])
    expect(menu.querySelector('a[href="/profile#notifications"]')).not.toBeNull()
    // The recap lives on Saved and the quiz on Profile, each in one place.
    expect(menu.querySelector('a[href="/recap"]')).toBeNull()
    expect(menu.querySelector('a[href="/welcome"]')).toBeNull()
  })

  it('sends a new account to the quiz with the address it was headed for', async () => {
    api.getMe.mockResolvedValue({ id: 1, email: 'russ@college.edu', username: 'russ', role: 'user', onboarded: false, incoming_requests: 0 })
    localStorage.setItem('yardbird.onboarded', 'false')
    const [{ AuthProvider }, { default: RequireOnboarded }] = await Promise.all([
      import('./AuthContext.jsx'),
      import('./components/RequireOnboarded.jsx'),
    ])
    const router = createMemoryRouter(
      [
        { path: '/welcome', element: h('p', null, 'quiz') },
        { element: h(RequireOnboarded), children: [{ path: '/catalog', element: h('p', null, 'catalog') }] },
      ],
      { initialEntries: ['/catalog?event=12#top'] },
    )
    const container = document.createElement('div')
    document.body.appendChild(container)
    const root = createRoot(container)
    await act(async () => root.render(h(AuthProvider, null, h(RouterProvider, { router }))))
    views.push({ root, container })
    expect(router.state.location.pathname).toBe('/welcome')
    expect(router.state.location.state).toEqual({ from: '/catalog?event=12#top' })
  })

  it('shows Admin in Settings for an admin', async () => {
    api.getMe.mockResolvedValue({ id: 1, email: 'admin@college.edu', username: 'russ', role: 'admin', onboarded: true, incoming_requests: 0 })
    screen(false)
    const { container } = await renderShell('/manage')
    expect(container.querySelector('.topbar-settings-current')).not.toBeNull()
    await act(async () => container.querySelector('.topbar-settings').click())
    expect([...container.querySelectorAll('.settings-menu .menu-item')].map(text)).toEqual(['Profile & preferences', 'Notifications', 'Admin', 'Sign out'])
    // No badge for no requests.
    expect(container.querySelector('.shell-badge')).toBeNull()
  })
})
