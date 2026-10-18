// The frame around every signed-in page: sticky top bar, then the page's own content
// (react-router renders the matched child route into <Outlet />).
import { Link, NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'

export default function Layout() {
  const { session, signOut } = useAuth()

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand">
            <img src="/logo.svg" alt="" />
            Yardbird
          </Link>
          <nav className="nav">
            {/* `end` stops "/" from counting as active on every other path. */}
            <NavLink to="/" end>Discover</NavLink>
            <NavLink to="/mine">My list</NavLink>
            {/* Shown from the role /me reported. Hiding the link is a courtesy, not
                security: the backend refuses every /admin call from a non-admin. */}
            {session.role === 'admin' && <NavLink to="/manage">Admin</NavLink>}
          </nav>
          <div className="topbar-right">
            <span>{session.email}</span>
            {/* Clearing the session makes RequireAuth redirect to /login by itself. */}
            <button type="button" className="btn btn-ghost" onClick={signOut}>
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className="page">
        <Outlet />
      </main>
    </>
  )
}
