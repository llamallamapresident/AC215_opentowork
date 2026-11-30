// Shared helpers: unique names per run, events posted through the ingest API, and a
// signed-up account. Every test makes its own users and events, so the suite can run
// against a database that already has data in it, and more than once.
import { API_URL } from '../playwright.config.js'

/** A short random tag of letters only, so it is one searchable word. */
export function tag() {
  let s = ''
  for (let i = 0; i < 8; i++) s += String.fromCharCode(97 + Math.floor(Math.random() * 26))
  return s
}

/** POST events through the extractor's ingest route; returns their titles. `category` is
 *  the extractor's hint (event.schema.json: career, social, academic or other), which the
 *  backend's rule tags turn into the taxonomy category of the same name. */
export async function seedEvents(request, word, { count = 2, category = 'social' } = {}) {
  const now = Date.now()
  const events = Array.from({ length: count }, (_, i) => {
    const start = new Date(now + (i + 1) * 26 * 3600_000)
    start.setUTCMinutes(0, 0, 0)
    return {
      source_id: 'e2e_tests',
      external_id: `${word}-${i}`,
      source_url: `https://example.edu/events/${word}-${i}`,
      title: `${word[0].toUpperCase()}${word.slice(1)} origami workshop ${i + 1}`,
      description: `Fold paper cranes with the ${word} club. Paper and snacks provided.`,
      category,
      start_time: start.toISOString(),
      end_time: new Date(start.getTime() + 2 * 3600_000).toISOString(),
      location: { name: 'Science Center Hall C', address: '1 Oxford St, Cambridge, MA 02138' },
      extracted_at: new Date(now).toISOString(),
    }
  })
  const res = await request.post(`${API_URL}/api/v1/events/ingest`, { data: events })
  if (!res.ok()) throw new Error(`ingest failed: ${res.status()} ${await res.text()}`)
  return events.map((e) => e.title)
}

/** Register through the API; returns { email, username, password, token }. */
export async function registerUser(request) {
  const word = tag()
  const user = { email: `e2e-${word}@example.com`, username: `e2e_${word}`, password: 'correct-horse-battery' }
  const res = await request.post(`${API_URL}/auth/register`, { data: user })
  if (!res.ok()) throw new Error(`register failed: ${res.status()} ${await res.text()}`)
  const { token } = await res.json()
  return { ...user, token }
}

export const bearer = (token) => ({ Authorization: `Bearer ${token}` })
