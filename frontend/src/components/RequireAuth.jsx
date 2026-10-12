// Route guard. Everything nested under it in App.jsx needs a session. Signed out? Go to
// /login and remember where we were, so the form can send the user back there afterwards.
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'

export default function RequireAuth() {
  const { session } = useAuth()
  const location = useLocation()

  if (!session) return <Navigate to="/login" replace state={{ from: location }} />
  return <Outlet />
}
