// One place that knows whether someone is signed in. Wraps the app (see main.jsx) and
// hands every component the session and the three actions through useAuth().
//
// The token itself is kept by auth.js in localStorage so it survives reloads. This
// context mirrors it in React state so the top bar and the route guard re-render the
// moment it changes. Nothing else in the app reads storage directly.
import { createContext, useContext, useEffect, useState } from 'react'
import api from './api.js'
import { getToken, getEmail, getRole, saveSession, saveRole, clearSession } from './auth.js'

const AuthContext = createContext(null)

// The role decides whether the admin area is shown. It is a convenience: the backend
// checks it on every /admin call anyway. So a failed /me is not an error here; the
// session stands and the role stays what it was. The exception is a 401, which
// request() already handles on its own (clears storage, back to /login).
async function fetchRole() {
  try {
    return (await api.getMe()).role
  } catch {
    return undefined
  }
}

export function AuthProvider({ children }) {
  // Lazy initializer: read storage once, on first render, not on every render.
  const [session, setSession] = useState(() => {
    const token = getToken()
    return token ? { token, email: getEmail(), role: getRole() } : null
  })

  // On a reload with an existing token, ask who we are once more: the role may have
  // changed since the last visit (ADMIN_EMAILS, or another admin changed it), and
  // sessions saved before roles existed have none stored.
  useEffect(() => {
    if (!getToken()) return undefined
    let cancelled = false
    fetchRole().then((role) => {
      if (cancelled || role === undefined) return
      saveRole(role)
      setSession((current) => (current ? { ...current, role } : current))
    })
    return () => {
      cancelled = true
    }
  }, [])

  async function start(email, { token }) {
    saveSession({ token, email }) // first, so that getMe() sends the new token
    const role = (await fetchRole()) ?? null
    saveRole(role)
    setSession({ token, email, role })
  }

  // The backend lowercases emails, so Austin@X and austin@x are one account. Doing the
  // same here keeps the top bar showing the account's email, not what was typed.
  const normalize = (email) => email.trim().toLowerCase()

  const value = {
    /** null when signed out, otherwise { token, email, role }. role is 'user', 'admin',
     *  or null until /me has answered. */
    session,
    signIn: async (email, password) => start(normalize(email), await api.login(normalize(email), password)),
    register: async (email, password) => start(normalize(email), await api.register(normalize(email), password)),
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
