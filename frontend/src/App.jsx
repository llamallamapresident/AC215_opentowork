// STUB: Yardbird frontend.
//
// What it stubs: the whole web app (login, feed, RSVP list).
// What it does: one page. Fetches GET /feed from VITE_API_BASE_URL and renders
// each EventCard (see contracts/openapi.yaml) as a card with a Like button that
// POSTs {action: "like"} to /events/{id}/interaction and shows "liked" on success.
// No routing, no auth, no state management library, minimal inline styling.
// What the real version should do: register/login pages that store the JWT and
// send it as a bearer token; an infinite-scroll feed using limit/cursor; like,
// dislike, and skip controls; RSVP buttons and a "my RSVPs" page; later an /ask box.
import { useEffect, useState } from 'react'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '')

function formatDate(iso) {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function EventCard({ event }) {
  const [liked, setLiked] = useState(false)

  async function like() {
    const res = await fetch(`${API_BASE_URL}/events/${event.id}/interaction`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'like' }),
    })
    if (res.ok) setLiked(true)
  }

  return (
    <article style={styles.card}>
      <h2 style={styles.title}>{event.title}</h2>
      <p style={styles.meta}>
        {formatDate(event.start_time)}
        {event.location_name ? ` · ${event.location_name}` : ''}
      </p>
      <p style={styles.meta}>
        {event.source_id}
        {event.category ? ` · ${event.category}` : ''}
      </p>
      <button onClick={like} disabled={liked} style={styles.button}>
        {liked ? 'liked' : 'Like'}
      </button>
    </article>
  )
}

export default function App() {
  const [events, setEvents] = useState([])
  const [error, setError] = useState(null)

  useEffect(() => {
    fetch(`${API_BASE_URL}/feed`)
      .then((res) => res.json())
      .then((page) => setEvents(page.events))
      .catch((err) => setError(String(err)))
  }, [])

  return (
    <main style={styles.page}>
      <h1>Yardbird feed</h1>
      <p style={styles.meta}>
        {events.length} events from {API_BASE_URL}
      </p>
      {error && <p style={{ color: 'crimson' }}>Could not load feed: {error}</p>}
      {events.map((event) => (
        <EventCard key={event.id} event={event} />
      ))}
    </main>
  )
}

const styles = {
  page: { maxWidth: 640, margin: '0 auto', padding: 16, fontFamily: 'system-ui, sans-serif' },
  card: { border: '1px solid #ddd', borderRadius: 8, padding: 16, marginBottom: 12 },
  title: { margin: '0 0 8px', fontSize: 18 },
  meta: { margin: '0 0 8px', color: '#555', fontSize: 14 },
  button: { padding: '6px 12px', cursor: 'pointer' },
}
