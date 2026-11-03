// Route guard for the admin pages, /manage/* (not /admin: behind the Ingress that prefix
// is the backend API). Nested under RequireAuth and Layout in App.jsx, so there
// is always a session and a top bar here; the only question is whether the session is
// an admin's. A non-admin gets a short note, not a trip to /login: 401 means "sign in
// again", 403 means "not for you", and the backend answers 403 to these calls anyway.
import { Link, Outlet } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'

export default function RequireAdmin() {
  const { session } = useAuth()

  if (session.role === 'admin') return <Outlet />
  // null: /me has not answered yet (a reload, or a session saved before roles existed).
  if (session.role === null) return <p className="muted">Checking your account…</p>
  return (
    <>
      <h1>Admin</h1>
      <p className="subtitle">You need an admin account to see this.</p>
      <p className="muted">
        You are signed in as {session.email}. <Link to="/">Back to Discover</Link>
      </p>
    </>
  )
}
