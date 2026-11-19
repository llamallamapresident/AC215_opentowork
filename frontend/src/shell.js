// The app shell's small decisions (components/Layout.jsx, BackToTop.jsx, AuthForm.jsx,
// App.jsx), kept out of React so they can be tested: the five destinations, when the
// phone tab bar steps aside, what Back to top says, the tab's title, where sign-in
// returns to, and what a failed sign-in says.

/** The five destinations, in tab order. `end` keeps "/" from lighting up on every page.
 *  Saved, the user's own plans, comes last, where YouTube keeps "You" and TikTok its
 *  favorites: the things you kept get a home of their own at the end of the bar. */
export const DESTINATIONS = Object.freeze([
  { to: '/', label: 'Discover', icon: 'compass', end: true },
  { to: '/catalog', label: 'Catalog', icon: 'grid', end: true },
  { to: '/social', label: 'Social', icon: 'people', end: true },
  { to: '/chat', label: 'Chat', icon: 'chat', end: true },
  { to: '/saved', label: 'Saved', icon: 'bookmark', end: true },
])

/** Phones: the five destinations move to a tab bar at the bottom of the screen. Keep in
 *  step with styles.css (--tabbar-h) and styles/shell.css. */
export const PHONE_QUERY = '(max-width: 600px)'

// <input> types that bring up a keyboard. Checkboxes, radios, ranges, buttons, date
// pickers and the rest do not, so focusing one leaves the tab bar in place.
const TYPING_INPUTS = new Set(['', 'text', 'search', 'email', 'password', 'url', 'tel', 'number'])

/** True for an element the user types into: the phone's keyboard is up while it has
 *  focus, and the tab bar steps aside for it. */
export function isTextField(el) {
  if (!el || el.nodeType !== 1) return false
  if (el.isContentEditable) return true
  const tag = el.tagName
  if (tag === 'TEXTAREA') return !el.readOnly && !el.disabled
  if (tag !== 'INPUT') return false
  return TYPING_INPUTS.has((el.getAttribute('type') ?? '').toLowerCase()) && !el.readOnly && !el.disabled
}

/**
 * What the Back to top pill does on a page: null (not shown: Discover's deck and Chat's
 * transcript scroll inside themselves, and the map view never scrolls; on phones the pill
 * would sit on the deck's corner button), 'today' on Catalog's date-sorted list, where
 * the top is today, or 'top'.
 */
export function backToTopMode(pathname, search = '') {
  const params = new URLSearchParams(search)
  if (pathname === '/' || pathname === '/chat') return null
  if (pathname === '/catalog') {
    if (params.get('view') === 'map') return null
    return params.get('sort') === 'match' ? 'top' : 'today'
  }
  return 'top'
}

/** The tab's title: "Catalog · Yardbird", or just the name with no page title. */
export function documentTitle(title) {
  return title ? `${title} · Yardbird` : 'Yardbird'
}

/**
 * The title the deepest matched route asks for: its handle's `title`, a string or a
 * function of the URL's query (Catalog says "Map" in its map view). Null when none does.
 */
export function routeTitle(matches, search = '') {
  const params = new URLSearchParams(search)
  for (let i = (matches?.length ?? 0) - 1; i >= 0; i -= 1) {
    const title = matches[i]?.handle?.title
    if (typeof title === 'function') return title(params)
    if (typeof title === 'string') return title
  }
  return null
}

/**
 * Where sign-in sends the user: back to the page RequireAuth bounced them from, with its
 * query and hash (an old link like /map?when=all#pins keeps all of it), else home. Only
 * an in-app path, never the sign-in pages themselves.
 */
export function returnPath(from) {
  const pathname = from?.pathname
  if (typeof pathname !== 'string' || !pathname.startsWith('/') || pathname.startsWith('//')) return '/'
  if (pathname === '/login' || pathname === '/register') return '/'
  return `${pathname}${from.search ?? ''}${from.hash ?? ''}`
}

/** The fields a 422 from /auth/* names (FastAPI's `loc`, without the leading "body"). */
function invalidFields(detail) {
  if (!Array.isArray(detail)) return []
  return detail.map((d) => (d?.loc ?? d?.path ?? []).filter((part) => part !== 'body')[0]).filter(Boolean)
}

/**
 * Friendly words for a failed sign-in or sign-up, never the backend's raw text (a 422
 * reads "email: value is not a valid email address: The part after the @-sign is a
 * special-use or reserved name…"). The two 409s say which of email or username is taken.
 */
export function authError(err) {
  const status = err?.status
  const detail = err?.detail
  if (!Number.isInteger(status) || status === 0) return "Couldn't reach Yardbird. Check your connection and try again."
  if (status === 401) return "That email and password don't match. Check them and try again."
  if (status === 409) {
    return typeof detail === 'string' && /username/i.test(detail)
      ? 'That username is taken. Try another one.'
      : "There's already an account with that email. Sign in instead."
  }
  if (status === 422) {
    const fields = invalidFields(detail)
    if (fields.includes('email')) return "That email address doesn't look right. Use your real one, like you@college.edu."
    if (fields.includes('username')) return 'That username is reserved or not allowed. Use 3 to 20 letters, digits or underscores.'
    if (fields.includes('password')) return 'Passwords need at least 8 characters.'
    return 'Something in the form needs another look.'
  }
  if (status === 429) return 'Too many tries. Wait a minute, then try again.'
  return 'Something went wrong on our side. Try again in a moment.'
}

/** The Social tab's badge: "9+" past nine, nothing for none (or not known yet). */
export function badgeText(count) {
  if (!Number.isFinite(count) || count <= 0) return null
  return count > 9 ? '9+' : String(count)
}
