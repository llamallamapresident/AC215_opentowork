import { Link } from 'react-router-dom'
import AuthForm from '../components/AuthForm.jsx'
import { useAuth } from '../AuthContext.jsx'

export default function Login() {
  const { signIn } = useAuth()
  return (
    <AuthForm
      title="Welcome to Yardbird"
      subtitle="Sign in to see your feed."
      buttonLabel="Sign in"
      passwordAutoComplete="current-password"
      action={signIn}
      footer={
        <>
          New here? <Link to="/register">Create an account</Link>
        </>
      }
    />
  )
}
