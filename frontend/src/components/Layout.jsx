// The frame around every signed-in page: sticky top bar, then the page's own content
// (react-router renders the matched child route into <Outlet />). The right end of the
// bar is one Settings menu: the account's email, the theme, the profile and the
// questionnaire, sign out. One menu, so the bar stays short on a phone.
import { Link, NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'
import { useTheme } from '../theme.js'
import BackToTop from './BackToTop.jsx'
import Dropdown from './Dropdown.jsx'
import { GearIcon, LogOutIcon, MoonIcon, SparkleIcon, SunIcon, UserIcon } from './icons.jsx'

// `end` stops "/" from counting as active on every other path.
const NAV = [
  { to: '/', label: 'Discover', end: true },
  { to: '/recommendations', label: 'AI Recommendations', end: true },
  { to: '/catalog', label: 'Catalog', end: true },
  { to: '/multi-day', label: 'Multi-day', end: true },
  { to: '/map', label: 'Map', end: true },
  { to: '/mine', label: 'My list', end: true },
  { to: '/friends', label: 'Friends', end: true },
  { to: '/chat', label: 'Ask', end: true },
]
// Admins only. No `end`: the link stays lit on /manage/users and the other admin pages.
const ADMIN_LINK = { to: '/manage', label: 'Admin', end: false }

const THEME_CHOICES = [
  ['dark', 'Dark', MoonIcon],
  ['light', 'Light', SunIcon],
]

/** The Settings menu. Links close it as they navigate; the theme switch keeps it open
 *  so the change can be seen. */
function SettingsMenu({ session, signOut }) {
  const [theme, setTheme] = useTheme()
  const label = (
    <>
      <GearIcon />
      <span className="topbar-settings-label">Settings</span>
    </>
  )
  return (
    <Dropdown label={label} ariaLabel="Settings" buttonClassName="btn btn-ghost topbar-settings" align="right" menuClassName="settings-menu">
      {(close) => (
        <>
          {/* The handle is the account's public name; the email is the login and stays
              in the tooltip. Accounts signed in before usernames existed have none until
              /me answers, so fall back to the email rather than showing nothing. */}
          <p className="menu-email" title={session.email}>
            {session.username ?? session.email}
          </p>
          <div className="menu-row">
            <span className="menu-row-label">Theme</span>
            <div className="mode-switch mode-switch-inline" role="radiogroup" aria-label="Theme">
              {THEME_CHOICES.map(([key, text, Icon]) => (
                <button key={key} type="button" role="radio" aria-checked={theme === key} className={theme === key ? 'on' : ''} onClick={() => setTheme(key)}>
                  <Icon size={13} />
                  {text}
                </button>
              ))}
            </div>
          </div>
          <Link to="/profile" className="menu-item" onClick={close} viewTransition>
            <UserIcon size={15} />
            Profile
          </Link>
          {/* The questionnaire again, prefilled with the saved answers (pages/Onboarding.jsx). */}
          <Link to="/welcome" className="menu-item" onClick={close}>
            <SparkleIcon size={15} />
            Redo the questionnaire
          </Link>
          {/* Clearing the session makes RequireAuth redirect to /login by itself. */}
          <button type="button" className="menu-item menu-item-last" onClick={() => { close(); signOut() }}>
            <LogOutIcon size={15} />
            Sign out
          </button>
        </>
      )}
    </Dropdown>
  )
}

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
            <SettingsMenu session={session} signOut={signOut} />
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
