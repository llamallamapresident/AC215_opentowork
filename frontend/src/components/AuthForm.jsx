// The sign-in card. Login and Register are the same form with different words and a
// different API call, so both pages render this and pass the differences as props.
//
// Register also asks for a username, the handle other people see; Login does not, so the
// field is behind `withUsername` and `action` takes it only on that page. A failure is
// said in plain words (shell.js authError), never the backend's own text.
import { useId, useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'
import { authError, returnPath } from '../shell.js'
import BrandMark from './BrandMark.jsx'
import '../styles/shell.css'

export default function AuthForm({
  title, subtitle, buttonLabel, passwordAutoComplete, action, footer, withUsername = false,
}) {
  const { session } = useAuth()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const hintId = useId()

  // Where to go once signed in: back to the page RequireAuth bounced us from, with its
  // query and hash (a shared /catalog?event=12 opens that event), else home. This also
  // covers "already signed in, opened /login by hand".
  if (session) return <Navigate to={returnPath(location.state?.from)} replace />

  async function handleSubmit(event) {
    event.preventDefault() // stop the browser from reloading the page with a GET
    setBusy(true)
    setError(null)
    try {
      // Register takes the username, Login does not: same form, two shapes.
      await action(...(withUsername ? [email, username, password] : [email, password]))
    } catch (err) {
      setError(authError(err))
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <form className="card auth-card" onSubmit={handleSubmit}>
        <Link to="/" className="brand">
          <BrandMark />
          Yardbird
        </Link>
        <h1>{title}</h1>
        <p className="subtitle">{subtitle}</p>

        <div className="field">
          <label htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@college.edu"
          />
        </div>
        {withUsername && (
          <div className="field">
            <label htmlFor="username">Username</label>
            <input
              id="username"
              type="text"
              autoComplete="username"
              required
              // The same rule the backend enforces (app/main.py USERNAME_PATTERN) and the
              // database checks, so the browser catches a bad handle before the round trip.
              pattern="[A-Za-z0-9_]{3,20}"
              minLength={3}
              maxLength={20}
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              aria-describedby={hintId}
            />
            <p className="field-hint muted" id={hintId}>
              How other people will find you. Letters, digits and underscore, 3 to 20 characters.
            </p>
          </div>
        )}
        <div className="field">
          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            autoComplete={passwordAutoComplete}
            required
            minLength={8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
          {busy ? 'One moment…' : buttonLabel}
        </button>
        <p className="muted auth-footer">{footer}</p>
      </form>
    </div>
  )
}
