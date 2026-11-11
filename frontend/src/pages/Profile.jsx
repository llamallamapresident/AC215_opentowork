// The profile page: the same questions as the onboarding questionnaire, all on one
// page, to change later. Loads GET /me/profile and saves the whole thing back with
// PUT /me/profile (the contract replaces, so every field travels every time).
//
// Above it, the account card: the username, which is a different thing entirely
// (PATCH /me, not the profile) and so has its own form and its own save button.
import { useEffect, useState } from 'react'
import api from '../api.js'
import { useAuth } from '../AuthContext.jsx'
import { STEPS } from '../components/ProfileForm.jsx'
import { fromSaved, toSaved } from '../profile.js'

/** The account card: the handle other people see. Its own form, because it saves
 *  through PATCH /me while the questionnaire below saves through PUT /me/profile. */
function AccountCard() {
  const { session, setUsername } = useAuth()
  const [value, setValue] = useState(session?.username ?? '')
  const [state, setState] = useState({ busy: false, saved: false, error: null })

  async function save(event) {
    event.preventDefault()
    setState({ busy: true, saved: false, error: null })
    try {
      const me = await api.changeUsername(value.trim().toLowerCase())
      setUsername(me.username)
      setValue(me.username) // what the backend stored, which may differ in case
      setState({ busy: false, saved: true, error: null })
    } catch (err) {
      setState({ busy: false, saved: false, error: err.message })
    }
  }

  const unchanged = value.trim().toLowerCase() === (session?.username ?? '')

  return (
    <section className="profile-section">
      <h2>Username</h2>
      <p className="muted">How other people find you. Letters, digits and underscore, 3 to 20 characters.</p>
      <form className="account-form" onSubmit={save}>
        <div className="field">
          <label htmlFor="account-username">Username</label>
          <input
            id="account-username"
            type="text"
            autoComplete="username"
            required
            pattern="[A-Za-z0-9_]{3,20}"
            minLength={3}
            maxLength={20}
            value={value}
            onChange={(e) => {
              setValue(e.target.value)
              setState((s) => ({ ...s, saved: false, error: null }))
            }}
          />
        </div>
        {state.error && <p className="form-error">{state.error}</p>}
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={state.busy || unchanged}>
            {state.busy ? 'Saving…' : 'Save username'}
          </button>
          {state.saved && <span className="muted">Saved.</span>}
        </div>
      </form>
    </section>
  )
}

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

      <AccountCard />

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
