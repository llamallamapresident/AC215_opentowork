// Where the signed-in session lives. localStorage survives reloads and is shared across
// tabs; sign out clears it. AuthContext wraps this in a React context so the top bar and
// the protected routes re-render when the session changes.
//
// The role is kept next to the token so an admin reloading /manage sees the page at
// once, before AuthContext has asked /me again. It is a hint for the UI, not a
// permission: the backend checks the role on every /admin call.

const TOKEN_KEY = 'yardbird.token'
const EMAIL_KEY = 'yardbird.email'
const USERNAME_KEY = 'yardbird.username'
const ROLE_KEY = 'yardbird.role'
const ONBOARDED_KEY = 'yardbird.onboarded'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function getEmail() {
  return localStorage.getItem(EMAIL_KEY)
}

/** The account's public handle, or null before /me has answered. Like the role, a hint
 *  for the UI only: the backend reads the username from the token's account, never from here. */
export function getUsername() {
  return localStorage.getItem(USERNAME_KEY)
}

/** 'user', 'admin', or null when not known yet. */
export function getRole() {
  return localStorage.getItem(ROLE_KEY)
}

/** Whether the account has been through the onboarding questionnaire: true, false, or
 *  null when not known yet (no /me answer, or a backend that does not report it). Kept
 *  so a reload sends a new account straight back to /welcome without a flash of the feed. */
export function getOnboarded() {
  const value = localStorage.getItem(ONBOARDED_KEY)
  return value === 'true' ? true : value === 'false' ? false : null
}

export function saveSession({ token, email, username = null, role = null, onboarded = null }) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(EMAIL_KEY, email)
  saveUsername(username)
  saveRole(role)
  saveOnboarded(onboarded)
}

export function saveUsername(username) {
  if (username) localStorage.setItem(USERNAME_KEY, username)
  else localStorage.removeItem(USERNAME_KEY)
}

export function saveOnboarded(onboarded) {
  if (onboarded === true || onboarded === false) localStorage.setItem(ONBOARDED_KEY, String(onboarded))
  else localStorage.removeItem(ONBOARDED_KEY)
}

export function saveRole(role) {
  if (role) localStorage.setItem(ROLE_KEY, role)
  else localStorage.removeItem(ROLE_KEY)
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(EMAIL_KEY)
  localStorage.removeItem(USERNAME_KEY)
  localStorage.removeItem(ROLE_KEY)
  localStorage.removeItem(ONBOARDED_KEY)
}
