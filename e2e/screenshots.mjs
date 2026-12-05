// Screenshots for docs/milestone4 (not a test; `node screenshots.mjs` with the stack up and
// Google Chrome installed): a demo account with a few picks and decisions, then each screen.
import { chromium, request as pwRequest } from '@playwright/test'

import { API_URL, FRONTEND_URL, assertDisposable } from './stack.js'

const FE = FRONTEND_URL
const API = API_URL
assertDisposable(FE, API)  // it signs up an account: the e2e stack only (stack.js)
const OUT = process.env.OUT ?? '../docs/milestone4/screenshots'
const api = await pwRequest.newContext()
const word = Math.random().toString(36).slice(2, 7)
const user = { email: `maya.${word}@example.com`, username: `maya_${word}`, password: 'correct-horse-battery' }
const H = (t) => ({ Authorization: `Bearer ${t}` })

const browser = await chromium.launch({ channel: 'chrome' })
async function newPage(size) {
  const ctx = await browser.newContext({ viewport: size, deviceScaleFactor: 2, ...(size.width < 500 ? { isMobile: true, hasTouch: true } : {}) })
  await ctx.addInitScript(() => { localStorage.setItem('yardbird.popup', 'off'); localStorage.setItem('yardbird.theme', 'dark') })
  return ctx.newPage()
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms))

// Sign up in the browser and photograph the quiz.
const page = await newPage({ width: 1280, height: 800 })
await page.goto(`${FE}/register`)
await page.getByLabel('Email').fill(user.email)
await page.getByLabel('Username').fill(user.username)
await page.getByLabel('Password').fill(user.password)
await page.getByRole('button', { name: 'Create account' }).click()
await page.waitForURL(/welcome/)
await wait(800)
await page.screenshot({ path: `${OUT}/welcome.png` })
await page.getByRole('button', { name: /Skip for now/ }).click()
await page.waitForURL((u) => !u.pathname.startsWith('/welcome'))

// Picks and a little history, through the API, so the feed has reasons.
const login = await (await api.post(`${API}/auth/login`, { data: user })).json()
const t = login.token
await api.put(`${API}/me/profile`, { headers: H(t), data: { categories: ['arts', 'academic'], less_categories: ['career'] } })
const feed = (await (await api.get(`${API}/feed`, { headers: H(t) })).json()).events
const arts = feed.filter((e) => e.category === 'arts' && e.image_url)
for (const e of arts.slice(0, 3)) await api.post(`${API}/events/${e.id}/interaction`, { headers: H(t), data: { action: 'like' } })
for (const e of arts.slice(3, 5)) await api.post(`${API}/events/${e.id}/rsvp`, { headers: H(t), data: { status: 'going' } })
const academic = feed.filter((e) => e.category === 'academic')
if (academic[0]) await api.post(`${API}/events/${academic[0].id}/rsvp`, { headers: H(t), data: { status: 'interested' } })

async function shoot(p, path, name, before) {
  await p.goto(`${FE}${path}`)
  await p.waitForLoadState('networkidle')
  await wait(1200)
  if (before) await before(p)
  await p.screenshot({ path: `${OUT}/${name}.png` })
  console.log('shot', name)
}

await shoot(page, '/', 'discover')
await shoot(page, '/', 'why', async (p) => {
  await p.locator('.deck-why-trigger').first().click()
  await wait(500)
})
await shoot(page, '/catalog', 'catalog')
await shoot(page, '/catalog?view=map', 'map', async () => wait(2500))
const pick = feed.find((e) => e.image_url && e.location_name) ?? feed[0]
await shoot(page, `/catalog?event=${pick.id}`, 'event', async () => wait(800))
await shoot(page, '/saved', 'saved')
await shoot(page, '/chat', 'chat', async (p) => {
  await p.getByPlaceholder('Ask about events on campus…').fill('any art or music events this week?')
  await p.getByRole('button', { name: 'Send' }).click()
  await p.locator('.chat-card, [class*="chat-pick"]').first().waitFor({ timeout: 30000 }).catch(() => {})
  await wait(1500)
})

const phone = await newPage({ width: 390, height: 844 })
await phone.goto(`${FE}/login`)
await phone.getByLabel('Email').fill(user.email)
await phone.getByLabel('Password').fill(user.password)
await phone.getByRole('button', { name: /Sign in/ }).click()
await phone.waitForURL((u) => !u.pathname.startsWith('/login'))
await shoot(phone, '/', 'phone-discover')
await shoot(phone, '/chat', 'phone-chat', async (p) => {
  await p.getByPlaceholder('Ask about events on campus…').fill('free events this weekend?')
  await p.getByRole('button', { name: 'Send' }).click()
  await wait(4000)
})
await browser.close()
console.log(JSON.stringify(user))
