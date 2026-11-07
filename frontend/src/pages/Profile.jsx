// The profile page: the same questions as the onboarding questionnaire, all on one
// page, to change later. Loads GET /me/profile and saves the whole thing back with
// PUT /me/profile (the contract replaces, so every field travels every time).
import { useEffect, useState } from 'react'
import api from '../api.js'
import { useAuth } from '../AuthContext.jsx'
import { STEPS } from '../components/ProfileForm.jsx'
import { fromSaved, toSaved } from '../profile.js'

export default function Profile() {
  const { markOnboarded } = useAuth()
  const [form, setForm] = useState(null) // null until the saved profile has loaded
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    let cancelled = false
    api.getMyProfile().then(
      (profile) => {
        if (!cancelled) setForm(fromSaved(profile))
      },
      (err) => {
        if (!cancelled) setError(err.message)
      },
    )
    return () => {
      cancelled = true
    }
  }, [])

  // Any edit after a save takes the "Saved." note away again.
  function edit(update) {
    setSaved(false)
    setForm(update)
  }

  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.putMyProfile(toSaved(form))
      markOnboarded() // an account that reached this page by hand before the questionnaire
      setSaved(true)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className="page-head">
        {/* Named, and its text fixed for the page, so saving never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-profile', viewTransitionClass: 'page-title' }}>
          <h1>Your profile</h1>
          <p className="subtitle">What your feed is tuned to. Change anything, then save.</p>
        </div>
      </div>

      {!form && !error && <p className="loading">Loading…</p>}
      {!form && error && <p className="error">{error}</p>}

      {form && (
        <form className="profile-form" onSubmit={save}>
          {STEPS.map(({ key, title, hint, Fields }) => (
            <section key={key} className="profile-section">
              <h2>{title}</h2>
              <p className="muted">{hint}</p>
              <Fields form={form} setForm={edit} />
            </section>
          ))}
          {error && <p className="form-error">{error}</p>}
          <div className="form-actions">
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? 'Saving…' : 'Save'}
            </button>
            {saved && <span className="muted">Saved.</span>}
          </div>
        </form>
      )}
    </>
  )
}
