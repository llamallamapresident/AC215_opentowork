// Routes. The sign-in pages are public. Everything else needs a session (RequireAuth);
// a new account sees the onboarding questionnaire at /welcome first (RequireOnboarded),
// and the rest shares the top bar (Layout). The event panel is not a route: list pages
// open it from ?event=<id> in their own URL. The admin pages add one more guard
// (RequireAdmin).
import { Link, Navigate, Route, createRoutesFromElements } from 'react-router-dom'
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
import Scout from './pages/Scout.jsx'
import MultiDay from './pages/MultiDay.jsx'
import MyList from './pages/MyList.jsx'
import MapPage from './pages/Map.jsx'
import Friends from './pages/Friends.jsx'
import Ask from './pages/Ask.jsx'
import AdminEvents from './pages/admin/Events.jsx'
import AdminEventDetail from './pages/admin/EventDetail.jsx'
import AdminNewEvent from './pages/admin/NewEvent.jsx'
import AdminSources from './pages/admin/Sources.jsx'
import AdminUsers from './pages/admin/Users.jsx'

function NotFound() {
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p className="muted">
        <Link to="/">Back to Discover</Link>
      </p>
    </div>
  )
}

// Passed to createBrowserRouter in main.jsx.
export const routes = createRoutesFromElements(
  <>
    {/* Full-screen pages with no top bar. */}
    <Route path="/login" element={<Login />} />
    <Route path="/register" element={<Register />} />

    {/* Signed-in area: RequireAuth bounces visitors to /login. */}
    <Route element={<RequireAuth />}>
      {/* The first-run questionnaire: signed in, full screen, no top bar yet. */}
      <Route path="/welcome" element={<Onboarding />} />

      {/* Everything else waits until the questionnaire was seen once; Layout adds the top bar. */}
      <Route element={<RequireOnboarded />}>
        <Route element={<Layout />}>
          {/* The swipe deck is the landing page; the browsing grid lives at /catalog. */}
          <Route path="/" element={<Discover />} />
          <Route path="/catalog" element={<Catalog />} />
          {/* "AI Recommendations": Scout's picks for today (POST /me/picks). No backend prefix. */}
          <Route path="/recommendations" element={<Scout />} />
          <Route path="/scout" element={<Navigate to="/recommendations" replace />} />
          {/* The deck's older addresses, from before the renames. */}
          <Route path="/discover" element={<Navigate to="/" replace />} />
          <Route path="/flit" element={<Navigate to="/" replace />} />
          <Route path="/multi-day" element={<MultiDay />} />
          <Route path="/mine" element={<MyList />} />
          <Route path="/map" element={<MapPage />} />
          {/* /people, not /friends: the Ingress gives /friends to the backend's friends API. */}
          <Route path="/people" element={<Friends />} />
          {/* /chat, not /ask: the Ingress gives /ask to the backend (k8s/60-ingress.yaml). */}
          <Route path="/chat" element={<Ask />} />
          {/* The questionnaire's answers, to change later. (/profile is not a backend prefix; /me/profile is the API.) */}
          <Route path="/profile" element={<Profile />} />

          {/* Admin area: same top bar, plus the role check. */}
          <Route element={<RequireAdmin />}>
            <Route path="/manage" element={<AdminEvents />} />
            <Route path="/manage/new" element={<AdminNewEvent />} />
            <Route path="/manage/events/:id" element={<AdminEventDetail />} />
            <Route path="/manage/sources" element={<AdminSources />} />
            <Route path="/manage/users" element={<AdminUsers />} />
          </Route>
        </Route>
      </Route>
    </Route>

    <Route path="*" element={<NotFound />} />
  </>,
)
