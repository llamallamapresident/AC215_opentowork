// Where the signed-in session lives. localStorage survives reloads and is shared across
// tabs; sign out clears it. AuthContext wraps this in a React context so the top bar and
// the protected routes re-render when the session changes.
//
// The role is kept next to the token so an admin reloading /manage sees the page at
// once, before AuthContext has asked /me again. It is a hint for the UI, not a
// permission: the backend checks the role on every /admin call.

const TOKEN_KEY = 'yardbird.token'
const EMAIL_KEY = 'yardbird.email'
const ROLE_KEY = 'yardbird.role'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function getEmail() {
  return localStorage.getItem(EMAIL_KEY)
}

/** 'user', 'admin', or null when not known yet. */
export function getRole() {
  return localStorage.getItem(ROLE_KEY)
}

export function saveSession({ token, email, role = null }) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(EMAIL_KEY, email)
  saveRole(role)
}

export function saveRole(role) {
  if (role) localStorage.setItem(ROLE_KEY, role)
  else localStorage.removeItem(ROLE_KEY)
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(EMAIL_KEY)
  localStorage.removeItem(ROLE_KEY)
}
