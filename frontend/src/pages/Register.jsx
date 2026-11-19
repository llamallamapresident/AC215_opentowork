import { Link, useLocation } from 'react-router-dom'
import AuthForm from '../components/AuthForm.jsx'
import { useAuth } from '../AuthContext.jsx'

export default function Register() {
  const { register } = useAuth()
  // Switching to the other form keeps the page RequireAuth sent the visitor here from.
  const { state } = useLocation()
  return (
    <AuthForm
      title="Create an account"
      subtitle="Then we'll show you what's on."
      buttonLabel="Create account"
      passwordAutoComplete="new-password"
      withUsername
      action={register}
      footer={
        <>
          Already have one? <Link to="/login" state={state}>Sign in</Link>
        </>
      }
    />
  )
}
