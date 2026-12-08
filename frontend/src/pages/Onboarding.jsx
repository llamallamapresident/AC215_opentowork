// The onboarding quiz (/welcome): shown once, after the first sign-in, before the feed.
// Two short steps of taps, nothing to type (ProfileForm QUIZ_STEPS): what you're into (and
// "I'm a…"), then when and how you like to go. The rest of the profile (specific kinds,
// what to see less of, schools) is on /profile. The answers are the profile
// (contracts/profile.schema.json, PUT /me/profile), which the feed reads as stated
// preferences from the first request on. Saving, or skipping, marks the account
// onboarded (GET /me), so RequireOnboarded stops sending people here.
//
// Full screen, with no top bar: nothing to wander off to half-way. Every step keeps a
// Skip button. Skip saves whatever was picked so far (possibly nothing), and it never
// fails: a 422 drops the picks it names and tries once more, and if saving still does
// not work the user goes on anyway, since the quiz is offered, not enforced.
//
// "Retake the quiz" on /profile opens it again (location state `from: '/profile'`),
// prefilled with the saved answers so retaking edits rather than wipes. An account that
// is already onboarded gets Cancel instead of Skip (leave without saving); Finish saves,
// and both go back to /profile.
//
// The answers so far and the step are kept in sessionStorage per account and run
// (profile.js quizDraft), so a reload, or a phone that drops the tab, picks up where the
// user was instead of saving an empty profile at the end. Finishing, skipping and
// cancelling forget the draft. Finishing with nothing picked says what that means first.
// The first run also tells the daily pop-up to stay a pill for the rest of this visit
// (picks.markFirstVisit): the new user sees the deck before anything else covers it.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import api from '../api.js'
import { useAuth } from '../AuthContext.jsx'
import BrandMark from '../components/BrandMark.jsx'
import { QUIZ_STEPS } from '../components/ProfileForm.jsx'
import { ArrowRightIcon, ChevronRightIcon } from '../components/icons.jsx'
import { dropInvalid, emptyProfile, forgetQuizDraft, friendlyError, fromSaved, isEmptyProfile, loadQuizDraft, saveQuizDraft, toSaved } from '../profile.js'
import { markFirstVisit } from '../picks.js'
import '../styles/profile.css'

/** Where Finish and Skip go: the page that opened the quiz (only an in-app path), else Discover. */
function returnPath(state) {
  const from = state?.from
  return typeof from === 'string' && from.startsWith('/') && !from.startsWith('//') && !from.startsWith('/welcome') ? from : '/'
}

/** PUT /me/profile, and once more without the entries a 422 named. */
async function saveProfile(body) {
  try {
    return await api.putMyProfile(body)
  } catch (err) {
    if (err?.status !== 422) throw err
    return api.putMyProfile(dropInvalid(body, err.detail))
  }
}

/** Grey shapes of a step while the saved answers load. */
function StepSkeleton() {
  return (
    <div className="prof-quiz-skeleton" aria-busy="true" aria-label="Loading your answers">
      <span className="prof-skel prof-skel-title" />
      <div className="prof-chips">
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className="prof-skel prof-skel-chip" />
        ))}
      </div>
      <div className="prof-cards">
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <span key={i} className="prof-skel prof-skel-card" />
        ))}
      </div>
    </div>
  )
}

export default function Onboarding() {
  const { session, markOnboarded } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const redo = session.onboarded === true
  const returnTo = returnPath(location.state)
  const draftKey = { user: session.email, run: redo ? 'redo' : 'first' }
  // A draft from before a reload wins: it is what the user was in the middle of.
  const [draft] = useState(() => loadQuizDraft(draftKey.user, draftKey.run))
  const [form, setForm] = useState(() => draft?.form ?? (redo ? null : emptyProfile())) // null while the saved answers load
  const [step, setStep] = useState(() => Math.min(draft?.step ?? 0, QUIZ_STEPS.length - 1))
  const [direction, setDirection] = useState('forward')
  const [busy, setBusy] = useState(null) // 'finish' | 'skip' while saving
  const [error, setError] = useState(null)
  const headingRef = useRef(null)
  const moved = useRef(false)

  useEffect(() => {
    if (!redo || draft) return undefined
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
  }, [redo, draft])

  // Every change to the answers or the step is kept for a reload.
  useEffect(() => {
    if (form) saveQuizDraft(draftKey.user, draftKey.run, { form, step })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [form, step])

  // A new step starts at its title: scrolled to the top, and read out first.
  useLayoutEffect(() => {
    if (!moved.current) return
    window.scrollTo({ top: 0 })
    headingRef.current?.focus({ preventScroll: true })
  }, [step])

  const current = QUIZ_STEPS[step]
  const last = step === QUIZ_STEPS.length - 1
  const picked = form !== null && !isEmptyProfile(form)

  function go(to) {
    moved.current = true
    setDirection(to > step ? 'forward' : 'back')
    setError(null)
    setStep(to)
  }

  function leave() {
    forgetQuizDraft(draftKey.user, draftKey.run)
    navigate(returnTo, { replace: true })
  }

  function done() {
    if (!redo) markFirstVisit(session.email)
    markOnboarded()
    leave()
  }

  // Save what is there and leave. Finish and Skip both end here.
  async function finish(kind) {
    if (busy) return
    setBusy(kind)
    setError(null)
    try {
      await saveProfile(toSaved(form ?? emptyProfile()))
    } catch (err) {
      if (kind === 'skip') {
        done() // Skip never strands anyone on the quiz.
        return
      }
      setError(friendlyError(err, 'save your answers'))
      setBusy(null)
      return
    }
    done()
  }

  // A retake (from /profile or Settings, from any page) saves edits; a first run starts the feed.
  const finishLabel = redo ? 'Save my answers' : "Show me what's on"

  return (
    <div className="prof-quiz">
      <header className="prof-quiz-top">
        <div className="prof-quiz-inner prof-quiz-topbar">
          <span className="brand">
            <BrandMark />
            <span>Yardbird</span>
          </span>
          {redo ? (
            // Retaking edits saved answers: Skip would save the half-made edit, so the
            // way out here is Cancel, which leaves the saved answers as they were.
            <button type="button" className="btn btn-ghost prof-skip" onClick={leave} disabled={busy !== null}>
              Cancel
            </button>
          ) : (
            <button type="button" className="btn btn-ghost prof-skip" onClick={() => finish('skip')} disabled={busy !== null || form === null}>
              {busy === 'skip' ? 'Skipping…' : picked ? 'Skip the rest' : 'Skip for now'}
            </button>
          )}
        </div>
      </header>

      <main className="prof-quiz-main">
        <div className="prof-quiz-inner">
          <ol className="prof-progress" aria-label="Progress">
            {QUIZ_STEPS.map((s, i) => (
              <li key={s.key} className={i === step ? 'current' : i < step ? 'done' : ''} aria-current={i === step ? 'step' : undefined}>
                <span className="sr-only">
                  Step {i + 1}: {s.title}
                  {i < step ? ' (done)' : ''}
                </span>
              </li>
            ))}
          </ol>
          <p className="prof-eyebrow">
            {redo ? 'Retake the quiz' : 'Set up your feed'} · Step {step + 1} of {QUIZ_STEPS.length}
          </p>
          <div key={current.key} className={`prof-quiz-step prof-quiz-${direction}`}>
            <h1 ref={headingRef} tabIndex={-1} className="prof-quiz-title">
              {current.title}
            </h1>
            <p className="prof-quiz-hint">{current.hint}</p>
            {form ? <current.Fields form={form} setForm={setForm} /> : <StepSkeleton />}
          </div>
        </div>
      </main>

      <footer className="prof-quiz-actions">
        <div className="prof-quiz-inner prof-quiz-actions-row">
          {error && (
            <p className="form-error prof-quiz-error" role="alert">
              {error}
            </p>
          )}
          {/* Finishing with nothing picked is allowed, but never by accident. */}
          {last && form !== null && !picked && !error && (
            <p className="prof-quiz-empty" role="status">
              {redo
                ? 'Nothing is picked, so saving clears your preferences.'
                : "Nothing picked yet: your feed will start with what's popular on campus."}
            </p>
          )}
          {step > 0 ? (
            <button type="button" className="btn prof-back" onClick={() => go(step - 1)} disabled={busy !== null}>
              <ChevronRightIcon size={14} />
              Back
            </button>
          ) : (
            <span />
          )}
          {last ? (
            <button type="button" className="btn btn-primary prof-next" onClick={() => finish('finish')} disabled={busy !== null || form === null}>
              {busy === 'finish' ? 'One moment…' : picked ? finishLabel : redo ? 'Save with no picks' : "See what's popular"}
            </button>
          ) : (
            <button type="button" className="btn btn-primary prof-next" onClick={() => go(step + 1)} disabled={busy !== null || form === null}>
              Next
              <ArrowRightIcon size={16} />
            </button>
          )}
        </div>
      </footer>
    </div>
  )
}
