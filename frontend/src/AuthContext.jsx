// One place that knows whether someone is signed in. Wraps the app (see main.jsx) and
// hands every component the session and the three actions through useAuth().
//
// The token itself is kept by auth.js in localStorage so it survives reloads. This
// context mirrors it in React state so the top bar and the route guard re-render the
// moment it changes. Nothing else in the app reads storage directly.
import { createContext, useContext, useEffect, useState } from 'react'
import api from './api.js'
import { getToken, getEmail, getUsername, getRole, getOnboarded, saveSession, saveUsername, saveRole, saveOnboarded, clearSession } from './auth.js'

const AuthContext = createContext(null)

// What /me says about the account. The role decides whether the admin area is shown;
// `onboarded` whether the questionnaire at /welcome does. Both are conveniences: the
// backend checks the role on every /admin call anyway, and the questionnaire is
// offered, not enforced. So a failed /me is not an error here; the session stands and
// both stay what they were. The exception is a 401, which request() already handles on
// its own (clears storage, back to /login). A backend that does not report `onboarded`
// yet leaves it null, and null never sends anyone to the questionnaire.
async function fetchMe() {
  try {
    const me = await api.getMe()
    return {
      username: me.username ?? null, // null on a backend from before usernames existed
      role: me.role,
      onboarded: typeof me.onboarded === 'boolean' ? me.onboarded : null,
    }
  } catch {
    return undefined
  }
}

export function AuthProvider({ children }) {
  // Lazy initializer: read storage once, on first render, not on every render.
  const [session, setSession] = useState(() => {
    const token = getToken()
    return token ? { token, email: getEmail(), username: getUsername(), role: getRole(), onboarded: getOnboarded() } : null
  })

  // On a reload with an existing token, ask who we are once more: the role may have
  // changed since the last visit (ADMIN_EMAILS, or another admin changed it), and
  // sessions saved before roles or onboarding existed have neither stored.
  useEffect(() => {
    if (!getToken()) return undefined
    let cancelled = false
    fetchMe().then((me) => {
      if (cancelled || me === undefined) return
      saveUsername(me.username)
      saveRole(me.role)
      saveOnboarded(me.onboarded)
      setSession((current) => (current ? { ...current, ...me } : current))
    })
    return () => {
      cancelled = true
    }
  }, [])

  async function start(email, { token }) {
    saveSession({ token, email }) // first, so that getMe() sends the new token
    const me = (await fetchMe()) ?? { username: null, role: null, onboarded: null }
    saveUsername(me.username)
    saveRole(me.role)
    saveOnboarded(me.onboarded)
    setSession({ token, email, ...me })
  }

  // The backend lowercases emails, so Austin@X and austin@x are one account. Doing the
  // same here keeps the top bar showing the account's email, not what was typed.
  const normalize = (email) => email.trim().toLowerCase()

  const value = {
    /** null when signed out, otherwise { token, email, username, role, onboarded }. role is 'user',
     *  'admin', or null until /me has answered; onboarded is true, false, or null (not
     *  known, which RequireOnboarded treats as "do not redirect"). */
    session,
    signIn: async (email, password) => start(normalize(email), await api.login(normalize(email), password)),
    // The username is lowercased on both sides, like the email: what the backend stores
    // is what the top bar shows, whatever case was typed.
    register: async (email, username, password) =>
      start(normalize(email), await api.register(normalize(email), normalize(username), password)),
    signOut: () => {
      clearSession()
      setSession(null)
    },
    /** After PATCH /me changed the handle, so the top bar shows it at once. */
    setUsername: (username) => {
      saveUsername(username)
      setSession((current) => (current ? { ...current, username } : current))
    },
    /** After the questionnaire was saved or skipped, so RequireOnboarded lets the user through. */
    markOnboarded: () => {
      saveOnboarded(true)
      setSession((current) => (current ? { ...current, onboarded: true } : current))
    },
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth() must be used inside <AuthProvider>')
  return ctx
}
