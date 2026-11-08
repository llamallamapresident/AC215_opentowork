// The onboarding questionnaire: shown once, after the first sign-in, before the feed.
// Four short steps, every one skippable; the answers are the profile
// (contracts/profile.schema.json, PUT /me/profile) that the feed ranking can seed a new
// user's tastes from, and that /profile lets them change later. Saving, or skipping,
// marks the account onboarded (GET /me), so RequireOnboarded stops sending people here.
//
// Full-screen like the sign-in pages: no top bar, nothing to wander off to half-way.
// Skip saves whatever was picked so far (possibly nothing), never throws picks away.
// An account that has been through it already (Settings > Redo the questionnaire)
// starts from its saved answers, so redoing it edits rather than wipes.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import api from '../api.js'
import { useAuth } from '../AuthContext.jsx'
import { STEPS } from '../components/ProfileForm.jsx'
import { emptyProfile, fromSaved, isEmptyProfile, toSaved } from '../profile.js'

export default function Onboarding() {
  const { session, markOnboarded } = useAuth()
  const navigate = useNavigate()
  const redo = session.onboarded === true
  const [form, setForm] = useState(() => (redo ? null : emptyProfile())) // null while the saved answers load

  useEffect(() => {
    if (!redo) return undefined
    let cancelled = false
    api.getMyProfile().then(
      (saved) => {
        if (!cancelled) setForm(fromSaved(saved))
      },
      () => {
        if (!cancelled) setForm(emptyProfile()) // could not load: start fresh rather than block
      },
    )
    return () => {
      cancelled = true
    }
  }, [redo])
  const [step, setStep] = useState(0)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const current = STEPS[step]
  const last = step === STEPS.length - 1
  const picked = form !== null && !isEmptyProfile(form)

  // Save what is there and go to the feed. Finish and Skip both end here.
  async function finish() {
    setBusy(true)
    setError(null)
    try {
      await api.putMyProfile(toSaved(form))
      markOnboarded()
      navigate('/', { replace: true })
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <div className="card wizard">
        <div className="wizard-top">
          <span className="brand">
            <img src="/logo.svg" alt="" />
            Yardbird
          </span>
          <button type="button" className="btn btn-ghost" onClick={finish} disabled={busy || form === null}>
            {picked ? 'Skip the rest' : 'Skip for now'}
          </button>
        </div>

        <ol className="steps" aria-label={`Step ${step + 1} of ${STEPS.length}`}>
          {STEPS.map((s, i) => (
            <li key={s.key} className={i === step ? 'current' : i < step ? 'done' : ''} />
          ))}
        </ol>
        <p className="eyebrow">
          {redo ? 'Your answers' : 'Set up your feed'} · Step {step + 1} of {STEPS.length}
        </p>
        <h1>{current.title}</h1>
        <p className="subtitle">{current.hint}</p>

        {form ? <current.Fields form={form} setForm={setForm} /> : <p className="loading muted">Loading your answers…</p>}

        {error && <p className="form-error">{error}</p>}

        <div className="wizard-actions">
          <button type="button" className="btn" onClick={() => setStep(step - 1)} disabled={step === 0 || busy}>
            Back
          </button>
          {last ? (
            <button type="button" className="btn btn-primary" onClick={finish} disabled={busy || form === null}>
              {busy ? 'One moment…' : "Show me what's on"}
            </button>
          ) : (
            <button type="button" className="btn btn-primary" onClick={() => setStep(step + 1)} disabled={busy || form === null}>
              Next
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
