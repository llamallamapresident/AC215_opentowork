// Route guard, nested inside RequireAuth. An account that has not been through the
// onboarding questionnaire goes to /welcome before anything else. `onboarded` is null
// until /me has answered, or against a backend that does not report it yet, and null
// never redirects: the questionnaire is offered to a known newcomer, not forced on an
// unknown. Saving or skipping it flips the flag (AuthContext markOnboarded).
import { Navigate, Outlet } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'

export default function RequireOnboarded() {
  const { session } = useAuth()
  if (session.onboarded === false) return <Navigate to="/welcome" replace />
  return <Outlet />
}
