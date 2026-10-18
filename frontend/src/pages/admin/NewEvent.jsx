// /manage/new: type in an event the scraper cannot reach. The backend stores it under
// source_id "manual" with a generated external_id, so no scraping run can touch it,
// and validates it like ingest: a bad URL or a missing title comes back as a 422,
// shown under the form. Title, start and the event page URL are the required ones.
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import api from '../../api.js'
import AdminNav from '../../components/AdminNav.jsx'
import EventFields from './EventFields.jsx'
import { emptyForm, manualEventFromForm } from './eventFields.js'

export default function AdminNewEvent() {
  const navigate = useNavigate()
  const [form, setForm] = useState(emptyForm)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const created = await api.adminCreateEvent(manualEventFromForm(form))
      navigate(`/manage/events/${created.id}`) // the new event's own page, with its id
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <>
      <AdminNav />
      <h1>Add an event</h1>
      <p className="subtitle">
        For events the scraper cannot reach. Stored under the source <code>manual</code>; times are in your time zone.
      </p>

      <form className="card" onSubmit={submit}>
        <EventFields values={form} onChange={setForm} disabled={busy} />
        {error && <p className="form-error">{error}</p>}
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? 'Adding…' : 'Add event'}
          </button>
          <span className="muted small">* required</span>
        </div>
      </form>
    </>
  )
}
