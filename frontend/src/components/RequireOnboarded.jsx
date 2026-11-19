// Route guard, nested inside RequireAuth. An account that has not been through the
// onboarding questionnaire goes to /welcome before anything else, carrying the address it
// was headed for, so a shared link opened by a new account still lands there once the
// quiz is done or skipped. `onboarded` is null until /me has answered, or against a
// backend that does not report it yet, and null never redirects: the questionnaire is
// offered to a known newcomer, not forced on an unknown. Saving or skipping it flips the
// flag (AuthContext markOnboarded).
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'

export default function RequireOnboarded() {
  const { session } = useAuth()
  const { pathname, search, hash } = useLocation()
  if (session.onboarded === false) return <Navigate to="/welcome" replace state={{ from: `${pathname}${search}${hash}` }} />
  return <Outlet />
}
