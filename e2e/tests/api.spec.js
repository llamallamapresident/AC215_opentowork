// System tests of the API on its own: the routes the website depends on, called over HTTP
// against the running backend and its Postgres (no fakes). Each test makes its own data.
import { test, expect } from '@playwright/test'
import { API_URL } from '../playwright.config.js'
import { bearer, registerUser, seedEvents, tag } from './helpers.js'

test('the backend is up and every route but /health needs a token', async ({ request }) => {
  const health = await request.get(`${API_URL}/health`)
  expect(health.status()).toBe(200)
  expect(await health.json()).toMatchObject({ status: 'ok' })
  expect((await request.get(`${API_URL}/feed`)).status()).toBe(401)
  expect((await request.post(`${API_URL}/ask`, { data: { question: 'jazz?' } })).status()).toBe(401)
})

test('ingest, feed, RSVP and plans work together', async ({ request }) => {
  const word = tag()
  const [title] = await seedEvents(request, word)
  const { token } = await registerUser(request)

  const feed = await request.get(`${API_URL}/feed`, { headers: bearer(token) })
  expect(feed.status()).toBe(200)
  const card = (await feed.json()).events.find((e) => e.title === title)
  expect(card, 'the ingested event is in the new user\'s feed').toBeTruthy()
  expect(card.rsvp_status).toBe('none')

  const rsvp = await request.post(`${API_URL}/events/${card.id}/rsvp`, { headers: bearer(token), data: { status: 'going' } })
  expect(rsvp.status()).toBe(204)
  const plans = await (await request.get(`${API_URL}/me/plans`, { headers: bearer(token) })).json()
  expect(plans.events.find((e) => e.id === card.id)?.rsvp_status).toBe('going')

  // Ingest is an upsert: posting the same events again updates, never duplicates.
  await seedEvents(request, word)
  const again = await (await request.get(`${API_URL}/feed`, { headers: bearer(token) })).json()
  expect(again.events.filter((e) => e.title === title)).toHaveLength(1)
})

test('the assistant answers with events from the feed, with or without a model', async ({ request }) => {
  const word = tag()
  const [title] = await seedEvents(request, word)
  const { token } = await registerUser(request)
  // Asked by its full title: the assistant always picks an event the student names, with or
  // without a model (a just-posted event is not embedded yet, so a vague question may not find it).
  const res = await request.post(`${API_URL}/ask`, { headers: bearer(token), data: { question: `tell me about ${title}` } })
  expect(res.status()).toBe(200)
  const body = await res.json()
  // CI runs llm-service without Google credentials (stub mode): the answer is then
  // "no_model", never a 502 or 503.
  expect(['answered', 'no_model']).toContain(body.status)
  expect(body.picks.map((p) => p.event.title)).toContain(title)
})

test('bad input is refused with a 4xx, not a crash', async ({ request }) => {
  const weak = await request.post(`${API_URL}/auth/register`, { data: { email: 'x@example.com', username: 'x_x', password: 'short' } })
  expect(weak.status()).toBe(422)
  const badEvent = await request.post(`${API_URL}/api/v1/events/ingest`, { data: [{ title: 'no source' }] })
  expect(badEvent.status()).toBe(422)
  const wrong = await request.post(`${API_URL}/auth/login`, { data: { email: 'nobody@example.com', password: 'whatever-it-is' } })
  expect(wrong.status()).toBe(401)
})
