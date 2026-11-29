// System tests of the user flows in a real browser: the website (nginx-served build) calling
// the backend, which reads and writes Postgres and asks llm-service. Runs at desktop and
// phone sizes (playwright.config.js projects).
import { test, expect } from '@playwright/test'
import { registerUser, seedEvents, tag } from './helpers.js'

// The daily-picks pop-up opens by itself at a calm moment; it would cover the page mid-test.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    try { localStorage.setItem('yardbird.popup', 'off') } catch { /* private mode */ }
  })
})

async function signUpInBrowser(page) {
  const word = tag()
  await page.goto('/register')
  await page.getByLabel('Email').fill(`e2e-${word}@example.com`)
  await page.getByLabel('Username').fill(`e2e_${word}`)
  await page.getByLabel('Password').fill('correct-horse-battery')
  await page.getByRole('button', { name: 'Create account' }).click()
  // A new account answers the quiz first; skipping it lands on Discover.
  await expect(page).toHaveURL(/\/welcome/)
  await page.getByRole('button', { name: /Skip for now/ }).click()
  await expect(page).toHaveURL(/\/$|\/\?/)
}

test('sign up, skip the quiz, find an event, say I\'ll go, and see it in Saved', async ({ page, request }) => {
  const word = tag()
  const [title] = await seedEvents(request, word)
  await signUpInBrowser(page)

  // Discover shows a deck of event cards.
  await expect(page.getByRole('button', { name: 'Next event' }).first()).toBeVisible()

  // Saved starts empty, and says so.
  await page.goto('/saved')
  await expect(page.locator('.saved-empty')).toBeVisible()

  // Catalog's search finds the event; its panel has I'll go.
  await page.goto(`/catalog?q=${word}&when=any`)
  await page.getByRole('link', { name: title, exact: true }).click()
  // The event panel (a side panel on desktop, a sheet on phones) holds the decision buttons.
  const plans = page.getByRole('group', { name: 'Your plans for this event' })
  await expect(page.getByRole('heading', { level: 2, name: title })).toBeVisible()
  await plans.getByRole('button', { name: "I'll go" }).click()
  await expect(plans.getByRole('button', { name: /Going/ })).toBeVisible()

  await page.goto('/saved')
  await expect(page.getByText(title, { exact: true }).first()).toBeVisible()
})

test('Chat answers a question with event cards', async ({ page, request }) => {
  const word = tag()
  const [title] = await seedEvents(request, word)
  await signUpInBrowser(page)
  await page.goto('/chat')
  await expect(page.getByText('What are you in the mood for?')).toBeVisible()  // the empty state
  await page.getByPlaceholder('Ask about events on campus…').fill(`any ${word} events this week?`)
  await page.getByRole('button', { name: 'Send' }).click()
  await expect(page.getByText(title, { exact: true }).first()).toBeVisible()
})

test('a wrong password shows an error, and the right one signs in', async ({ page, request }) => {
  const user = await registerUser(request)
  await page.goto('/login')
  await page.getByLabel('Email').fill(user.email)
  await page.getByLabel('Password').fill('not-the-password')
  await page.getByRole('button', { name: /Sign in/ }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await page.getByLabel('Password').fill(user.password)
  await page.getByRole('button', { name: /Sign in/ }).click()
  await expect(page).not.toHaveURL(/\/login/)
})
