// One place that knows whether someone is signed in. Wraps the app (see main.jsx) and
// hands every component the session and the three actions through useAuth().
//
// The token itself is kept by auth.js in localStorage so it survives reloads. This
// context mirrors it in React state so the top bar and the route guard re-render the
// moment it changes. Nothing else in the app reads storage directly.
import { createContext, useContext, useState } from 'react'
import api from './api.js'
import { getToken, getEmail, saveSession, clearSession } from './auth.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  // Lazy initializer: read storage once, on first render, not on every render.
  const [session, setSession] = useState(() => {
    const token = getToken()
    return token ? { token, email: getEmail() } : null
  })

  function start(email, { token }) {
    saveSession({ token, email })
    setSession({ token, email })
  }

  const value = {
    /** null when signed out, otherwise { token, email }. */
    session,
    signIn: async (email, password) => start(email, await api.login(email, password)),
    register: async (email, password) => start(email, await api.register(email, password)),
    signOut: () => {
      clearSession()
      setSession(null)
    },
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth() must be used inside <AuthProvider>')
  return ctx
}
