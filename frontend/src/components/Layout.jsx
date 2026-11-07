// The frame around every signed-in page: sticky top bar, then the page's own content
// (react-router renders the matched child route into <Outlet />).
import { Link, NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'
import BackToTop from './BackToTop.jsx'

// `end` stops "/" from counting as active on every other path.
const NAV = [
  { to: '/', label: 'Discover', end: true },
  { to: '/catalog', label: 'Catalog', end: true },
  { to: '/multi-day', label: 'Multi-day', end: true },
  { to: '/mine', label: 'My list', end: true },
  { to: '/chat', label: 'Ask', end: true },
]
// Admins only. No `end`: the link stays lit on /manage/users and the other admin pages.
const ADMIN_LINK = { to: '/manage', label: 'Admin', end: false }

export default function Layout() {
  const { session, signOut } = useAuth()
  // Shown from the role /me reported. Hiding the link is a courtesy, not security: the
  // backend refuses every /admin call from a non-admin.
  const links = session.role === 'admin' ? [...NAV, ADMIN_LINK] : NAV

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
            {/* viewTransition: switching pages cross-fades, and tiles present on both glide. */}
            {/* The active link's highlight is one named element (nav-pill), so moving
                between pages slides it from link to link (styles.css). */}
            {links.map(({ to, label, end }) => (
              <NavLink key={to} to={to} end={end} viewTransition>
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
            {/* The account's email opens the profile page; on a phone the link reads "Profile". */}
            <Link to="/profile" className="topbar-email" title="Your profile" viewTransition>
              <span className="topbar-email-long">{session.email}</span>
              <span className="topbar-email-short">Profile</span>
            </Link>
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
