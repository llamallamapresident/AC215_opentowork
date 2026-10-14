// Where the signed-in session lives. localStorage survives reloads and is shared across
// tabs; sign out clears it. Step 2 wraps this in a React context so the top bar and the
// protected routes re-render when the session changes.

const TOKEN_KEY = 'yardbird.token'
const EMAIL_KEY = 'yardbird.email'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

export function getEmail() {
  return localStorage.getItem(EMAIL_KEY)
}

export function saveSession({ token, email }) {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(EMAIL_KEY, email)
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(EMAIL_KEY)
}
