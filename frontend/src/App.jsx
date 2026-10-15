// Routes. The sign-in pages are public. Everything else needs a session (RequireAuth)
// and shares the top bar (Layout). The event panel is not a route: list pages open it
// from ?event=<id> in their own URL.
import { Link, Route, createRoutesFromElements } from 'react-router-dom'
import Layout from './components/Layout.jsx'
import RequireAuth from './components/RequireAuth.jsx'
import Login from './pages/Login.jsx'
import Register from './pages/Register.jsx'
import Discover from './pages/Discover.jsx'
import MyList from './pages/MyList.jsx'
import MultiDay from './pages/MultiDay.jsx'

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

    {/* Signed-in area: RequireAuth bounces visitors to /login, Layout adds the top bar. */}
    <Route element={<RequireAuth />}>
      <Route element={<Layout />}>
        <Route path="/" element={<Discover />} />
        <Route path="/multi-day" element={<MultiDay />} />
        <Route path="/mine" element={<MyList />} />
      </Route>
    </Route>

    <Route path="*" element={<NotFound />} />
  </>,
)
