// Routes. Five destinations share the shell (Layout): Discover, the swipe deck, at /;
// Catalog at /catalog (the list, or the map with ?view=map); Social at /social (friends'
// plans and the friends themselves); Chat at /chat (the assistant); Saved at /saved (the
// user's own plans). Profile, the recap (/recap) and the admin pages hang off the Settings menu. The sign-in pages are public. Everything else needs a session
// (RequireAuth); a new account sees the onboarding questionnaire at /welcome first
// (RequireOnboarded). The event panel is not a route: pages open it from ?event=<id> in
// their own URL. The admin pages add one more guard (RequireAdmin).
//
// Every route sits under Root, which names the browser tab after the page (each route's
// `handle.title`) and restores scroll per page.
import { useEffect } from 'react'
import {
  Link, Navigate, Outlet, Route, ScrollRestoration, createRoutesFromElements, useLocation, useMatches, useSearchParams,
} from 'react-router-dom'
import Layout from './components/Layout.jsx'
import RequireAuth from './components/RequireAuth.jsx'
import RequireOnboarded from './components/RequireOnboarded.jsx'
import RequireAdmin from './components/RequireAdmin.jsx'
import Login from './pages/Login.jsx'
import Register from './pages/Register.jsx'
import Onboarding from './pages/Onboarding.jsx'
import Profile from './pages/Profile.jsx'
import Catalog from './pages/Catalog.jsx'
import Discover from './pages/Discover.jsx'
import Social from './pages/Social.jsx'
import Chat from './pages/Chat.jsx'
import Saved from './pages/Saved.jsx'
import Recap from './pages/Recap.jsx'
import AdminEvents from './pages/admin/Events.jsx'
import AdminEventDetail from './pages/admin/EventDetail.jsx'
import AdminNewEvent from './pages/admin/NewEvent.jsx'
import AdminSources from './pages/admin/Sources.jsx'
import AdminUsers from './pages/admin/Users.jsx'
import { BirdIcon, CompassIcon, GridIcon } from './components/icons.jsx'
import { documentTitle, routeTitle } from './shell.js'

/** An old address (a bookmark, a shared link) lands on its new home with everything it
 *  carried: its query merged into the target's, and its hash. The target's own keys win,
 *  since they are what the move means (/people?tab=x is still the friends tab). `rename`
 *  rewrites values the new page spells differently. `replace`, so Back skips the old
 *  address. */
function Redirect({ to, rename }) {
  const location = useLocation()
  const [pathname, query = ''] = to.split('?')
  const own = new URLSearchParams(query)
  const params = new URLSearchParams(own)
  for (const [key, value] of new URLSearchParams(location.search)) {
    if (!own.has(key)) params.append(key, value)
  }
  rename?.(params)
  const search = params.toString()
  return <Navigate replace to={{ pathname, search: search ? `?${search}` : '', hash: location.hash }} />
}

// The old Map page's "All" is the Catalog's "any date"; its "today" and "week" mean the same there.
function mapWhen(params) {
  if (params.get('when') === 'all') params.set('when', 'any')
}

// Pages that moved when the app went to its destinations, and where each went. The daily
// picks open over Discover from ?picks=1, so Scout's old addresses land there; the user's
// own plans left Social for Saved.
const MOVED = [
  { from: '/map', to: '/catalog?view=map', rename: mapWhen },
  { from: '/multi-day', to: '/catalog' },
  { from: '/mine', to: '/saved' },
  { from: '/people', to: '/social?tab=friends' },
  { from: '/recommendations', to: '/?picks=1' },
  { from: '/scout', to: '/?picks=1' },
  { from: '/discover', to: '/' },
  { from: '/flit', to: '/' },
]

/** /social?who=mine was Social's own plans, which are Saved now: it goes there with the
 *  rest of its query (an ?event= still opens) and its hash. Any other ?who= is the
 *  friends' plans Social shows anyway; a friend's (?friend=) or the Friends tab stays. */
function SocialRoute() {
  const [params] = useSearchParams()
  if (params.get('who') === 'mine' && !params.has('friend') && params.get('tab') !== 'friends') {
    return <Redirect to="/saved" rename={(p) => p.delete('who')} />
  }
  return <Social />
}

/**
 * The frame of every route: the tab's title ("Catalog · Yardbird", from the deepest
 * route's handle) and scroll restoration keyed by path, so each destination opens at the
 * top, or where it was left on Back, while ?event=, filters and tabs within a page keep
 * the scroll where it is.
 */
function Root() {
  const matches = useMatches()
  const { search } = useLocation()
  const title = documentTitle(routeTitle(matches, search))
  useEffect(() => {
    document.title = title
  }, [title])
  return (
    <>
      <Outlet />
      <ScrollRestoration getKey={(location) => location.pathname} />
    </>
  )
}

/** Inside the Layout, so a mistyped or stale address still has the tabs to go on from,
 *  besides its own two ways on. Its look is in styles/shell.css, which Layout loads. */
function NotFound() {
  const { pathname } = useLocation()
  return (
    <section className="shell-notfound" aria-labelledby="notfound-title">
      <div className="shell-notfound-mark" aria-hidden="true">
        <BirdIcon size={30} />
      </div>
      {/* Named, and its text fixed, like every page title. */}
      <h1 id="notfound-title" style={{ viewTransitionName: 'page-title-notfound', viewTransitionClass: 'page-title' }}>
        This page flew off
      </h1>
      <p>
        There's nothing at <code>{pathname}</code>. The link may be old, or mistyped.
      </p>
      <div className="shell-notfound-actions">
        <Link to="/" className="btn btn-primary" viewTransition>
          <CompassIcon size={16} />
          Back to Discover
        </Link>
        <Link to="/catalog" className="btn" viewTransition>
          <GridIcon size={16} />
          Browse the Catalog
        </Link>
      </div>
    </section>
  )
}

// Passed to createBrowserRouter in main.jsx.
export const routes = createRoutesFromElements(
  <Route element={<Root />}>
    {/* Full-screen pages with no top bar. */}
    <Route path="/login" element={<Login />} handle={{ title: 'Sign in' }} />
    <Route path="/register" element={<Register />} handle={{ title: 'Create an account' }} />

    {/* Old addresses, outside the guards: each forwards to its new page, which applies its
        own (a signed-out visitor is then sent to sign in, and returns to the new address). */}
    {MOVED.map(({ from, to, rename }) => (
      <Route key={from} path={from} element={<Redirect to={to} rename={rename} />} />
    ))}

    {/* Signed-in area: RequireAuth bounces visitors to /login. */}
    <Route element={<RequireAuth />}>
      {/* The first-run questionnaire: signed in, full screen, no top bar yet. */}
      <Route path="/welcome" element={<Onboarding />} handle={{ title: 'Welcome' }} />

      {/* Everything else waits until the questionnaire was seen once; Layout adds the top bar. */}
      <Route element={<RequireOnboarded />}>
        <Route element={<Layout />}>
          {/* The swipe deck is the landing page; the browsing list and map live at /catalog. */}
          <Route path="/" element={<Discover />} handle={{ title: 'Discover' }} />
          <Route
            path="/catalog"
            element={<Catalog />}
            handle={{ title: (params) => (params.get('view') === 'map' ? 'Map' : 'Catalog') }}
          />
          {/* /social, not /friends: the Ingress gives /friends to the backend's friends API. */}
          <Route path="/social" element={<SocialRoute />} handle={{ title: 'Social' }} />
          {/* /chat, not /ask: the Ingress gives /ask to the backend (k8s/60-ingress.yaml). */}
          <Route path="/chat" element={<Chat />} handle={{ title: 'Chat' }} />
          {/* The user's own plans (GET /me/plans); /saved is no backend prefix. */}
          <Route path="/saved" element={<Saved />} handle={{ title: 'Saved' }} />
          {/* The recap of the events the user went to (GET /me/recap); /recap is no backend prefix. */}
          <Route path="/recap" element={<Recap />} handle={{ title: 'Recap' }} />
          {/* The stated preferences, to change later. (/profile is not a backend prefix; /me/profile is the API.) */}
          <Route path="/profile" element={<Profile />} handle={{ title: 'Profile' }} />

          {/* Admin area: same top bar, plus the role check. */}
          <Route element={<RequireAdmin />} handle={{ title: 'Admin' }}>
            <Route path="/manage" element={<AdminEvents />} />
            <Route path="/manage/new" element={<AdminNewEvent />} />
            <Route path="/manage/events/:id" element={<AdminEventDetail />} />
            <Route path="/manage/sources" element={<AdminSources />} />
            <Route path="/manage/users" element={<AdminUsers />} />
          </Route>

          {/* Any other address. Here rather than at the top level: a signed-out visitor is
              asked to sign in first (RequireAuth keeps the address), so no public page is needed. */}
          <Route path="*" element={<NotFound />} handle={{ title: 'Page not found' }} />
        </Route>
      </Route>
    </Route>
  </Route>,
)
