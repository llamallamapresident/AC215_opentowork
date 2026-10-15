// The frame around every signed-in page: sticky top bar, then the page's own content
// (react-router renders the matched child route into <Outlet />).
import { Link, NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'
import BackToTop from './BackToTop.jsx'

const NAV = [
  { to: '/', label: 'Discover' },
  { to: '/multi-day', label: 'Multi-day' },
  { to: '/mine', label: 'My list' },
]

export default function Layout() {
  const { session, signOut } = useAuth()

  return (
    <>
      {/* Named so view transitions leave it in place instead of fading it with the page. */}
      <header className="topbar" style={{ viewTransitionName: 'topbar' }}>
        <div className="topbar-inner">
          <Link to="/" className="brand">
            <img src="/logo.svg" alt="" />
            <span>Yardbird</span>
          </Link>
          <nav className="nav">
            {/* `end` stops "/" from counting as active on every other path. */}
            {/* viewTransition: switching pages cross-fades, and tiles present on both glide. */}
            {/* The active link's highlight is one named element (nav-pill), so moving
                between pages slides it from link to link (styles.css). */}
            {NAV.map(({ to, label }) => (
              <NavLink key={to} to={to} end viewTransition>
                {({ isActive }) => (
                  <>
                    {isActive && <span className="nav-pill" style={{ viewTransitionName: 'nav-pill' }} />}
                    {label}
                  </>
                )}
              </NavLink>
            ))}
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
      <BackToTop />
    </>
  )
}
