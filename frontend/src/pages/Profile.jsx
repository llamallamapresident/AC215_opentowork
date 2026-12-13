// The profile page (/profile): how Yardbird sees the user, and what they have told it.
// One section at a time, chosen from a short menu beside it (a row above it on phones)
// and named in the address's hash, so links can open any of them:
//
//   Your taste (no hash)     GET /me/taste, drawn by TasteSummary: the written profile the
//                            assistant reads (worded to the user, the exact text folded),
//                            the tastes that move the Discover order, and the crowd's
//                            favourites
//   #preferences             the quiz's questions, all on one page (ProfileForm
//                            PreferencesForm), saved with PUT /me/profile; the contract
//                            replaces, so every field travels every time. A sticky bar
//                            appears once something changed (and a dot on the menu's
//                            Preferences), and leaving with unsaved changes asks first.
//                            Saving refreshes the taste area.
//   #notifications           the daily email and WhatsApp (components/NotificationSettings.jsx;
//                            the email's "Email settings" link lands here)
//   #account                 the username, a different thing entirely (PATCH /me), with
//                            its own form and button
//
// Every section stays mounted (the others `hidden`), so switching keeps unsaved edits.
//
// "Retake the quiz" opens /welcome prefilled with the saved answers; it comes back here.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useBlocker, useLocation, useNavigate } from 'react-router-dom'
import api from '../api.js'
import { useAuth } from '../AuthContext.jsx'
import Modal, { ModalHeader } from '../components/Modal.jsx'
import { CheckIcon } from '../components/icons.jsx'
import NotificationSettings from '../components/NotificationSettings.jsx'
import { PreferencesForm } from '../components/ProfileForm.jsx'
import TasteSummary from '../components/TasteSummary.jsx'
import { dropInvalid, friendlyError, fromSaved, sameProfile, toSaved } from '../profile.js'
import '../styles/profile.css'

const USERNAME_RULE = 'Use 3 to 20 characters: letters, digits or underscore.'
// How long the preferences wait for the taste area above them (see Profile).
const TASTE_WAIT_MS = 1500

// The page's sections, one shown at a time; the address's hash names the open one.
export const SECTIONS = [
  { id: 'taste', label: 'Your taste' },
  { id: 'preferences', label: 'Preferences' },
  { id: 'notifications', label: 'Notifications' },
  { id: 'account', label: 'Account' },
]

/** The open section for a location hash: '#notifications' → 'notifications'; anything
 *  else (none, an old anchor) → 'taste'. */
export function sectionOf(hash) {
  const id = String(hash ?? '').replace(/^#/, '')
  return SECTIONS.some((s) => s.id === id) ? id : 'taste'
}

/** The username's errors in plain words: the backend's 422 is a validator's list. */
function usernameError(err) {
  if (err?.status === 409) return 'That username is taken. Try another.'
  if (err?.status === 422) {
    return /reserved/i.test(String(err.message)) ? 'That username is reserved. Try another.' : USERNAME_RULE
  }
  return friendlyError(err, 'change your username')
}

/** The account card: the handle other people see. Its own form, because it saves
 *  through PATCH /me while the preferences save through PUT /me/profile. */
function AccountCard() {
  const { session, setUsername } = useAuth()
  const [value, setValue] = useState(session?.username ?? '')
  const [state, setState] = useState({ busy: false, saved: false, error: null })

  async function save(event) {
    event.preventDefault()
    // Checked here, in the page's own words, rather than by the browser's bubble
    // ("Please match the requested format."), which says nothing about the rule.
    if (!/^[A-Za-z0-9_]{3,20}$/.test(value.trim())) {
      setState({ busy: false, saved: false, error: USERNAME_RULE })
      return
    }
    setState({ busy: true, saved: false, error: null })
    try {
      const me = await api.changeUsername(value.trim().toLowerCase())
      setUsername(me.username)
      setValue(me.username) // what the backend stored, which may differ in case
      setState({ busy: false, saved: true, error: null })
    } catch (err) {
      setState({ busy: false, saved: false, error: usernameError(err) })
    }
  }

  const unchanged = value.trim().toLowerCase() === (session?.username ?? '')

  return (
    <section className="prof-card-section prof-account" aria-labelledby="account-title">
      <h2 id="account-title" className="prof-section-title">
        Account
      </h2>
      <form className="prof-account-form" onSubmit={save} noValidate>
        <div className="field">
          <label htmlFor="account-username">Username</label>
          <div className="prof-account-row">
            <span className="prof-at" aria-hidden="true">
              @
            </span>
            <input
              id="account-username"
              type="text"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              required
              pattern="[A-Za-z0-9_]{3,20}"
              minLength={3}
              maxLength={20}
              aria-describedby="account-username-hint"
              aria-invalid={state.error ? true : undefined}
              value={value}
              onChange={(e) => {
                setValue(e.target.value)
                setState((s) => ({ ...s, saved: false, error: null }))
              }}
            />
            <button type="submit" className="btn" disabled={state.busy || unchanged}>
              {state.busy ? 'Saving…' : 'Change'}
            </button>
          </div>
          <p id="account-username-hint" className="prof-note">
            How friends find you. Letters, digits and underscore, 3 to 20 characters.
          </p>
        </div>
        <p className={state.error ? 'form-error' : 'prof-saved-note'} role="status">
          {state.error ?? (state.saved ? 'Username saved.' : '')}
        </p>
      </form>
      {session?.email && (
        <p className="prof-note">
          Signed in as <span className="prof-email">{session.email}</span>
        </p>
      )}
    </section>
  )
}

/** Placeholder rows in the preferences' shape while GET /me/profile loads. */
function PreferencesSkeleton() {
  return (
    <div className="prof-prefs" aria-busy="true" aria-label="Loading your preferences">
      {[3, 6, 5].map((n, i) => (
        <section key={i} className="prof-pref">
          <span className="prof-skel prof-skel-title" />
          <div className="prof-chips">
            {Array.from({ length: n }, (_, j) => (
              <span key={j} className="prof-skel prof-skel-chip" />
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}

/** Asks before leaving with unsaved changes: in-app navigation through the router's
 *  blocker, closing or reloading the tab through the browser's own prompt. */
function useLeaveGuard(dirty) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (!dirty) return undefined
    const warn = (event) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])
  return blocker
}

export default function Profile() {
  const { markOnboarded } = useAuth()
  const { hash } = useLocation()
  const navigate = useNavigate()
  const section = sectionOf(hash)
  const [saved, setSaved] = useState(null) // the profile as last loaded or saved (form shape)
  const [form, setForm] = useState(null) // null until the saved profile has loaded
  const [loadError, setLoadError] = useState(null)
  const [taste, setTaste] = useState(null)
  const [tasteError, setTasteError] = useState(null)
  const [save, setSave] = useState({ busy: false, error: null, done: false })
  // The taste area's loaded height is anyone's guess (a newcomer's two lines, a regular's
  // bars), so the preferences under it wait for it, rather than appearing and then being
  // pushed down a screen when it arrives. A slow /me/taste holds them back no longer
  // than TASTE_WAIT_MS.
  const [tasteWaited, setTasteWaited] = useState(false)
  const keepEditing = useRef(null)
  const dirty = Boolean(form && saved && !sameProfile(form, saved))
  const blocker = useLeaveGuard(dirty)

  const loadProfile = useCallback(() => {
    setLoadError(null)
    return api.getMyProfile().then(
      (profile) => {
        const loaded = fromSaved(profile)
        setSaved(loaded)
        setForm(loaded)
      },
      (err) => setLoadError(friendlyError(err, 'load your preferences')),
    )
  }, [])

  const loadTaste = useCallback(() => {
    setTasteError(null)
    return api.getMyTaste().then(setTaste, (err) => setTasteError(err))
  }, [])

  useEffect(() => {
    loadProfile()
    loadTaste()
  }, [loadProfile, loadTaste])

  useEffect(() => {
    const timer = setTimeout(() => setTasteWaited(true), TASTE_WAIT_MS)
    return () => clearTimeout(timer)
  }, [])
  const prefsShown = Boolean(taste || tasteError || tasteWaited)

  // "Saved" shows for a moment after a save, then the bar goes.
  useEffect(() => {
    if (!save.done) return undefined
    const timer = setTimeout(() => setSave((s) => ({ ...s, done: false })), 2600)
    return () => clearTimeout(timer)
  }, [save.done])

  // Any edit takes a "Saved" or an error away again.
  function edit(update) {
    setSave((s) => (s.done || s.error ? { busy: false, error: null, done: false } : s))
    setForm(update)
  }

  async function submit(event) {
    event?.preventDefault()
    if (!dirty || save.busy) return
    setSave({ busy: true, error: null, done: false })
    const body = toSaved(form)
    try {
      let stored
      try {
        stored = await api.putMyProfile(body)
      } catch (err) {
        if (err?.status !== 422) throw err
        // A pick the backend refuses (a slug it no longer knows) should not hold the rest
        // hostage: save without the entries it named, and say so.
        stored = await api.putMyProfile(dropInvalid(body, err.detail))
        const kept = fromSaved(stored)
        setSaved(kept)
        setForm(kept)
        markOnboarded()
        setSave({ busy: false, error: null, done: true, note: 'Saved, without a few picks Yardbird no longer offers.' })
        loadTaste()
        return
      }
      const kept = fromSaved(stored ?? body)
      setSaved(kept)
      setForm(kept)
      markOnboarded() // an account that reached this page by hand before the questionnaire
      setSave({ busy: false, error: null, done: true })
      loadTaste()
    } catch (err) {
      setSave({ busy: false, error: friendlyError(err), done: false })
    }
  }

  function discard() {
    setForm(saved)
    setSave({ busy: false, error: null, done: false })
  }

  const barShown = dirty || save.busy || save.done || Boolean(save.error)
  // Show the other sections at once when one of them is open: nothing above them to wait for.
  const prefsReady = prefsShown || section !== 'taste'

  return (
    <>
      <div className="page-head prof-head">
        {/* Named, and its text fixed for the page, so saving never redraws it. */}
        <div style={{ viewTransitionName: 'page-title-profile', viewTransitionClass: 'page-title' }}>
          <h1>Your profile</h1>
        </div>
        <Link to="/welcome" state={{ from: '/profile' }} className="btn prof-retake">
          Retake the quiz
        </Link>
      </div>

      <div className="prof-layout">
        {/* One section at a time, named in the address (#preferences, #notifications,
            #account), so the email's "Email settings" link and Settings' Notifications open
            the right one, and Back steps through them. */}
        <nav className="prof-tabs" aria-label="Profile sections">
          {SECTIONS.map(({ id, label }) => (
            <Link
              key={id}
              to={{ hash: id === 'taste' ? '' : `#${id}` }}
              replace
              preventScrollReset
              className={`prof-tab${section === id ? ' on' : ''}`}
              aria-current={section === id ? 'page' : undefined}
            >
              {label}
              {id === 'preferences' && dirty && <span className="prof-tab-dot" aria-label="unsaved changes" />}
            </Link>
          ))}
        </nav>

        <div className="prof-panes">
          <div className="prof-pane" hidden={section !== 'taste'}>
            <TasteSummary taste={taste} error={tasteError} onRetry={loadTaste} />
          </div>

          {prefsReady && (
            <section
              id="preferences"
              className="prof-pane prof-prefs-section"
              aria-labelledby="preferences-title"
              tabIndex={-1}
              hidden={section !== 'preferences'}
            >
          <div className="prof-prefs-head">
            <h2 id="preferences-title" className="prof-section-title">
              Your preferences
            </h2>
            <p className="prof-note">
              More of raises those events in your feed and Less of lowers them; nothing is hidden. What you do here (hearts,
              saves, Not for me) counts for more as it adds up.
            </p>
          </div>

          {form ? (
            <form onSubmit={submit} noValidate>
              <PreferencesForm form={form} setForm={edit} />
              <div className={`prof-savebar${barShown ? ' shown' : ''}`} aria-hidden={!barShown} inert={barShown ? undefined : true}>
                <p className={`prof-savebar-text${save.error ? ' prof-savebar-error' : ''}`} role={save.error ? 'alert' : 'status'}>
                  {save.error ??
                    (save.busy ? (
                      'Saving…'
                    ) : save.done && !dirty ? (
                      <span className="prof-savebar-done">
                        <CheckIcon size={16} />
                        {save.note ?? 'Saved. Your feed is updated.'}
                      </span>
                    ) : (
                      'Unsaved changes'
                    ))}
                </p>
                {dirty && (
                  <button type="button" className="btn btn-ghost" onClick={discard} disabled={save.busy}>
                    Discard
                  </button>
                )}
                {dirty && (
                  <button type="submit" className="btn btn-primary" disabled={save.busy}>
                    {save.busy ? 'Saving…' : 'Save changes'}
                  </button>
                )}
              </div>
            </form>
          ) : loadError ? (
            <div className="prof-empty" role="alert">
              <p>{loadError}</p>
              <button type="button" className="btn" onClick={loadProfile}>
                Try again
              </button>
            </div>
          ) : (
            <PreferencesSkeleton />
          )}
            </section>
          )}

          {/* Each in its own section; in the page they come after the preferences. */}
          {prefsReady && (
            <div className="prof-pane" hidden={section !== 'notifications'}>
              <NotificationSettings />
            </div>
          )}
          {prefsReady && (
            <div className="prof-pane" hidden={section !== 'account'}>
              <AccountCard />
            </div>
          )}
        </div>
      </div>

      <Modal
        open={blocker.state === 'blocked'}
        onClose={() => blocker.reset?.()}
        label="Leave without saving?"
        initialFocusRef={keepEditing}
        variant="center"
      >
        <ModalHeader title="Leave without saving?" onClose={() => blocker.reset?.()} />
        <div className="modal-body">
          <p className="prof-note">Your changes to your preferences aren't saved yet.</p>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={() => blocker.proceed?.()}>
            Leave without saving
          </button>
          <button
            type="button"
            className="btn btn-primary"
            ref={keepEditing}
            onClick={() => {
              blocker.reset?.()
              if (section !== 'preferences') navigate({ hash: '#preferences' }, { replace: true, preventScrollReset: true })
              requestAnimationFrame(() => document.getElementById('preferences')?.querySelector('.prof-savebar button[type="submit"]')?.focus())
            }}
          >
            Keep editing
          </button>
        </div>
      </Modal>
    </>
  )
}

