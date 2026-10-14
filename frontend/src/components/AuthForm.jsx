// The sign-in card. Login and Register are the same form with different words and a
// different API call, so both pages render this and pass the differences as props.
import { useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'

export default function AuthForm({ title, subtitle, buttonLabel, passwordAutoComplete, action, footer }) {
  const { session } = useAuth()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  // Where to go once signed in: back to the page RequireAuth bounced us from, else home.
  // This also covers "already signed in, opened /login by hand".
  if (session) return <Navigate to={location.state?.from?.pathname ?? '/'} replace />

  async function handleSubmit(event) {
    event.preventDefault() // stop the browser from reloading the page with a GET
    setBusy(true)
    setError(null)
    try {
      await action(email, password) // on success the provider sets session; see above
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <div className="auth-page">
      <form className="card auth-card" onSubmit={handleSubmit}>
        <Link to="/" className="brand">
          <img src="/logo.svg" alt="" />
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

        {error && <p className="form-error">{error}</p>}

        <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
          {busy ? 'One moment…' : buttonLabel}
        </button>
        <p className="muted auth-footer">{footer}</p>
      </form>
    </div>
  )
}
