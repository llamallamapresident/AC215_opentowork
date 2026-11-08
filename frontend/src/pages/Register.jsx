import { Link } from 'react-router-dom'
import AuthForm from '../components/AuthForm.jsx'
import { useAuth } from '../AuthContext.jsx'

export default function Register() {
  const { register } = useAuth()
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
          Already have one? <Link to="/login">Sign in</Link>
        </>
      }
    />
  )
}
