// System tests of the onboarding quiz (/welcome: frontend/src/pages/Onboarding.jsx and the
// pickers in components/ProfileForm.jsx), in a real browser at desktop and phone sizes.
// user-flows.spec.js presses Skip on the quiz's first screen; these answer it, and follow the
// answers through every layer they reach:
//
//   the browser    four steps of picks, then Finish        (Onboarding.jsx)
//   the API        PUT /me/profile stores them             (GET /me/profile reads them back)
//   the account    onboarded for good                      (GET /me, and / stops redirecting)
//   the ranking    a card explained by a pick              ("You asked for ...", ranking.explain)
//   /profile       the saved picks shown as picked         (Profile.jsx, PreferencesForm)
import { test, expect } from '@playwright/test'
import { API_URL } from '../playwright.config.js'
import { bearer, registerUser, seedEvents, tag } from './helpers.js'

// The daily-picks pop-up opens by itself at a calm moment; it would cover the page mid-test.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    try { localStorage.setItem('yardbird.popup', 'off') } catch { /* private mode */ }
  })
})

/** Sign in through the login page. An account that has not answered the quiz goes to it first. */
async function signIn(page, user) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(user.email)
  await page.getByLabel('Password').fill(user.password)
  await page.getByRole('button', { name: /Sign in/ }).click()
  await expect(page).toHaveURL(/\/welcome/)
}

/** The quiz step on screen, by its title (each step's <h1>). */
const stepTitle = (page, title) => page.getByRole('heading', { level: 1, name: title })

/** GET a backend route as the user. */
async function getJson(request, path, token) {
  const res = await request.get(`${API_URL}${path}`, { headers: bearer(token) })
  expect(res.status(), `GET ${path}`).toBe(200)
  return res.json()
}

test('a new account answers all four steps, and the feed and the profile page use the answers', async ({ page, request }) => {
  // Academic events, not the social ones the other tests post: a pick only becomes a reason
  // on a card when the tag is not on most upcoming events (ranking.common_tags).
  const word = tag()
  const [title] = await seedEvents(request, word, { category: 'academic' })
  const user = await registerUser(request)
  await signIn(page, user)
  const next = page.getByRole('button', { name: 'Next', exact: true })

  // Step 1: what they're into. A category card is a toggle button (aria-pressed).
  await expect(stepTitle(page, 'What are you into?')).toBeVisible()
  const academic = page.getByRole('group', { name: 'Kinds of events' }).getByRole('button', { name: /^Academic/ })
  await academic.click()
  await expect(academic).toHaveAttribute('aria-pressed', 'true')
  await next.click()

  // Step 2: when they like to go.
  await expect(stepTitle(page, 'When do you like to go?')).toBeVisible()
  const evenings = page.getByRole('group', { name: 'When' }).getByRole('button', { name: /^Evenings/ })
  await evenings.click()
  await expect(evenings).toHaveAttribute('aria-pressed', 'true')
  await next.click()

  // Step 3: what they'd rather see less of.
  await expect(stepTitle(page, "Anything you'd rather skip?")).toBeVisible()
  const lessCareer = page.getByRole('group', { name: 'Less of: kinds of events' }).getByRole('button', { name: 'Career', exact: true })
  await lessCareer.click()
  await expect(lessCareer).toHaveAttribute('aria-pressed', 'true')
  await next.click()

  // Step 4: whose events. The last step's button finishes instead of going on.
  await expect(stepTitle(page, 'Whose events?')).toBeVisible()
  const seas = page.getByRole('group', { name: 'More of: organizers' }).getByRole('button', { name: 'Harvard SEAS', exact: true })
  await seas.click()
  await expect(seas).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('button', { name: "Show me what's on" }).click()

  // Finishing lands on Discover, and the account stays onboarded: a reload does not go back.
  await expect(page).toHaveURL(/\/$|\/\?/)
  await expect(page.getByRole('button', { name: 'Next event' }).first()).toBeVisible()
  await page.reload()
  await expect(page).not.toHaveURL(/\/welcome/)

  // The API: the answers were stored (PUT /me/profile) and the account is onboarded.
  expect((await getJson(request, '/me', user.token)).onboarded).toBe(true)
  const profile = await getJson(request, '/me/profile', user.token)
  expect(profile.categories).toContain('academic')
  expect(profile.tags).toContain('evening')
  expect(profile.less_categories).toContain('career')
  expect(profile.sources).toContain('harvard_seas')

  // The ranking: the posted academic event's card says it is there because they asked.
  const feed = await getJson(request, '/feed', user.token)
  const card = feed.events.find((e) => e.title === title)
  expect(card, 'the posted event is in the feed').toBeTruthy()
  const labels = (card.reasons ?? []).map((r) => `${r.kind}: ${r.label}`)
  expect(labels.some((l) => l.startsWith('profile: You asked for')), `reasons: ${labels.join(' | ')}`).toBe(true)

  // /profile reads the saved answers back as picked chips.
  await page.goto('/profile')
  await expect(page.getByRole('heading', { level: 1, name: 'Your profile' })).toBeVisible()
  await expect(page.getByRole('group', { name: 'More of: kinds of events' }).getByRole('button', { name: 'Academic', exact: true }))
    .toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('group', { name: 'More of: organizers' }).getByRole('button', { name: 'Harvard SEAS', exact: true }))
    .toHaveAttribute('aria-pressed', 'true')
  await showLessOf(page, 'Kinds of events')
  await expect(page.getByRole('group', { name: 'Less of: kinds of events' }).getByRole('button', { name: 'Career', exact: true }))
    .toHaveAttribute('aria-pressed', 'true')
})

/** On a phone, /profile shows one list of each kind at a time behind a More of | Less of
 *  switch (ProfileForm Twin), so tap Less of first, as a phone user would. On a wide screen
 *  both lists are side by side and the switch is not shown. */
async function showLessOf(page, kind) {
  const lessOf = page.getByRole('radiogroup', { name: `${kind}: which list` }).getByRole('radio', { name: /^Less of/ })
  if (await lessOf.isVisible()) await lessOf.click()
}

test('a reload half-way through keeps the answers, and Skip saves what was picked', async ({ page, request }) => {
  const user = await registerUser(request)
  await signIn(page, user)

  await page.getByRole('group', { name: 'Kinds of events' }).getByRole('button', { name: /^Arts & Culture/ }).click()
  await page.getByRole('button', { name: 'Next', exact: true }).click()
  await expect(stepTitle(page, 'When do you like to go?')).toBeVisible()

  // The draft lives in sessionStorage (profile.js quizDraft): a reload, or a phone that
  // drops the tab, comes back to the same step with the same picks.
  await page.reload()
  await expect(stepTitle(page, 'When do you like to go?')).toBeVisible()
  await page.getByRole('button', { name: 'Back' }).click()
  await expect(page.getByRole('group', { name: 'Kinds of events' }).getByRole('button', { name: /^Arts & Culture/ }))
    .toHaveAttribute('aria-pressed', 'true')

  // With something picked, Skip says "Skip the rest" and saves the picks so far.
  await page.getByRole('button', { name: 'Skip the rest' }).click()
  await expect(page).toHaveURL(/\/$|\/\?/)
  expect((await getJson(request, '/me', user.token)).onboarded).toBe(true)
  expect((await getJson(request, '/me/profile', user.token)).categories).toEqual(['arts'])
})
