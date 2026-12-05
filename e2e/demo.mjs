// The design document's demo (not a test; `node demo.mjs` with the stack up and Google Chrome
// installed): one new student's path through the app, captured as frames that make-gif.py
// joins into docs/milestone4/screenshots/demo.gif.
import { mkdirSync } from 'node:fs'
import { chromium, request as pwRequest } from '@playwright/test'

import { API_URL, FRONTEND_URL, assertDisposable } from './stack.js'

const FE = FRONTEND_URL
const API = API_URL
assertDisposable(FE, API)  // it signs up an account: the e2e stack only (stack.js)
const OUT = process.env.OUT ?? 'demo-frames'
mkdirSync(OUT, { recursive: true })

const word = Math.random().toString(36).slice(2, 7)
const user = { email: `sam.${word}@example.com`, username: `sam_${word}`, password: 'correct-horse-battery' }
const wait = (ms) => new Promise((r) => setTimeout(r, ms))
let n = 0
const frames = []
async function frame(page, hold, label) {
  const file = `${OUT}/${String(++n).padStart(2, '0')}.png`
  await page.screenshot({ path: file })
  frames.push({ file, hold, label })
}

const browser = await chromium.launch({ channel: 'chrome' })
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
await ctx.addInitScript(() => { localStorage.setItem('yardbird.popup', 'off'); localStorage.setItem('yardbird.theme', 'dark') })
const page = await ctx.newPage()

// Sign up, then the quiz.
await page.goto(`${FE}/register`)
await page.getByLabel('Email').fill(user.email)
await page.getByLabel('Username').fill(user.username)
await page.getByLabel('Password').fill(user.password)
await frame(page, 1600, 'Sign up')
await page.getByRole('button', { name: 'Create account' }).click()
await page.waitForURL(/welcome/)
await wait(700)
await frame(page, 1800, 'The quiz')

// Pick interests through the API (the quiz's own PUT), then leave the quiz.
const api = await pwRequest.newContext()
const { token } = await (await api.post(`${API}/auth/login`, { data: user })).json()
await api.put(`${API}/me/profile`, { headers: { Authorization: `Bearer ${token}` }, data: { categories: ['arts', 'academic'] } })
await page.getByRole('button', { name: /Skip for now/ }).click()
await page.waitForURL((u) => !u.pathname.startsWith('/welcome'))
await page.waitForLoadState('networkidle')
await wait(1200)
await frame(page, 2200, 'Discover')
await page.locator('.deck-why-trigger').first().click()
await wait(500)
await frame(page, 2600, 'Why this is recommended')

// Catalog: search, open an event, I'll go.
const feed = (await (await api.get(`${API}/feed`, { headers: { Authorization: `Bearer ${token}` } })).json()).events
const pick = feed.find((e) => e.image_url && e.category === 'arts') ?? feed.find((e) => e.image_url) ?? feed[0]
await page.goto(`${FE}/catalog?event=${pick.id}`)
await page.waitForLoadState('networkidle')
await wait(1200)
await frame(page, 1800, 'An event in Catalog')
const plans = page.getByRole('group', { name: 'Your plans for this event' })
await plans.getByRole('button', { name: "I'll go" }).click()
await wait(700)
await frame(page, 1600, "I'll go")
await page.goto(`${FE}/saved`)
await page.waitForLoadState('networkidle')
await wait(1000)
await frame(page, 1800, 'Saved')

// Chat: a question answered by the model, with event cards.
await page.goto(`${FE}/chat`)
await wait(600)
await page.getByPlaceholder('Ask about events on campus…').fill('any art or music events this week?')
await frame(page, 1200, 'Ask a question')
await page.getByRole('button', { name: 'Send' }).click()
await wait(500)
await frame(page, 900, 'Thinking')
await page.locator('.chat-card, [class*="chat-pick"]').first().waitFor({ timeout: 30000 })
await wait(1500)
await frame(page, 3600, 'The answer, with event cards')
await page.mouse.wheel(0, 500)
await wait(800)
await frame(page, 3000, 'More picks')

await browser.close()
console.log(JSON.stringify({ user: user.username, frames }))
