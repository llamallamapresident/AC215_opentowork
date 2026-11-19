// One place that knows whether someone is signed in. Wraps the app (see main.jsx) and
// hands every component the session and the three actions through useAuth().
//
// The token itself is kept by auth.js in localStorage so it survives reloads. This
// context mirrors it in React state so the top bar and the route guard re-render the
// moment it changes. Nothing else in the app reads storage directly.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import api from './api.js'
import { getToken, getEmail, getUsername, getRole, getOnboarded, saveSession, saveUsername, saveRole, saveOnboarded, clearSession } from './auth.js'

const AuthContext = createContext(null)

// What /me says about the account. The role decides whether the admin area is shown;
// `onboarded` whether the questionnaire at /welcome does; `incomingRequests` is the
// Social tab's badge (friend requests waiting on this user). All conveniences: the
// backend checks the role on every /admin call anyway, and the questionnaire is
// offered, not enforced. So a failed /me is not an error here; the session stands and
// they stay what they were. The exception is a 401, which request() already handles on
// its own (clears storage, back to /login). A backend that does not report `onboarded`
// yet leaves it null, and null never sends anyone to the questionnaire; one that does
// not report `incoming_requests` leaves the badge off.
async function fetchMe() {
  try {
    const me = await api.getMe()
    return {
      username: me.username ?? null, // null on a backend from before usernames existed
      role: me.role,
      onboarded: typeof me.onboarded === 'boolean' ? me.onboarded : null,
      incomingRequests: Number.isInteger(me.incoming_requests) ? me.incoming_requests : null,
    }
  } catch {
    return undefined
  }
}

// How often coming back to the tab may ask /me again for the badge.
const BADGE_REFRESH_MS = 2 * 60 * 1000

export function AuthProvider({ children }) {
  // Lazy initializer: read storage once, on first render, not on every render.
  const [session, setSession] = useState(() => {
    const token = getToken()
    return token
      ? { token, email: getEmail(), username: getUsername(), role: getRole(), onboarded: getOnboarded(), incomingRequests: null }
      : null
  })
  const askedAt = useRef(0)

  /** Ask /me again and keep what it says. Nothing happens when it fails or nobody is signed in. */
  const refreshMe = useCallback(async () => {
    if (!getToken()) return
    const token = getToken()
    askedAt.current = Date.now()
    const me = await fetchMe()
    // Signed out, or signed in as someone else, while it was out: not this session's news.
    if (me === undefined || getToken() !== token) return
    saveUsername(me.username)
    saveRole(me.role)
    saveOnboarded(me.onboarded)
    setSession((current) => (current && current.token === token ? { ...current, ...me } : current))
  }, [])

  // On a reload with an existing token, ask who we are once more: the role may have
  // changed since the last visit (ADMIN_EMAILS, or another admin changed it), and
  // sessions saved before roles or onboarding existed have neither stored.
  useEffect(() => {
    refreshMe()
  }, [refreshMe])

  // Coming back to the tab after a while: a friend request may have arrived meanwhile.
  // At most once every BADGE_REFRESH_MS, so flicking between tabs costs nothing.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === 'visible' && Date.now() - askedAt.current > BADGE_REFRESH_MS) refreshMe()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [refreshMe])

  // Stable, so a page can name it in an effect's dependencies.
  const setIncomingRequests = useCallback((count) => {
    if (!Number.isInteger(count) || count < 0) return
    setSession((current) => (current && current.incomingRequests !== count ? { ...current, incomingRequests: count } : current))
  }, [])

  async function start(email, { token }) {
    saveSession({ token, email }) // first, so that getMe() sends the new token
    askedAt.current = Date.now()
    const me = (await fetchMe()) ?? { username: null, role: null, onboarded: null, incomingRequests: null }
    saveUsername(me.username)
    saveRole(me.role)
    saveOnboarded(me.onboarded)
    setSession({ token, email, ...me })
  }

  // The backend lowercases emails, so Austin@X and austin@x are one account. Doing the
  // same here keeps the top bar showing the account's email, not what was typed.
  const normalize = (email) => email.trim().toLowerCase()

  const value = {
    /** null when signed out, otherwise { token, email, username, role, onboarded,
     *  incomingRequests }. role is 'user', 'admin', or null until /me has answered;
     *  onboarded is true, false, or null (not known, which RequireOnboarded treats as "do
     *  not redirect"); incomingRequests is how many friend requests wait on the user (the
     *  Social tab's badge), null until /me has answered. */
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
    /** Ask /me again (the badge after a friends action made elsewhere). */
    refreshMe,
    /** The badge from a list just loaded (Social's requests), with no extra call. */
    setIncomingRequests,
  }

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth() must be used inside <AuthProvider>')
  return ctx
}
