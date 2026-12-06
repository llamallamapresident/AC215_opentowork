// The frame around every signed-in page: the sticky top bar, the page's own content
// (react-router renders the matched child route into <Outlet />), and the five
// destinations: Discover, Catalog, Social, Chat and Saved (shell.js DESTINATIONS).
//
// Wide screens carry the destinations as tabs in the top bar. Phones (600px and under)
// carry them in a tab bar fixed to the bottom of the screen, under the thumb, and the
// top bar keeps only the logo and Settings. One <nav> is rendered either way, so there
// is exactly one nav-pill: the highlight that slides between tabs (a view-transition
// name must be unique). The tab bar sits outside .topbar, whose backdrop-filter would
// make it the containing block of anything fixed inside it, and it steps aside while a
// text field has focus, when the phone's keyboard needs the room.
//
// The right end of the top bar is one Settings menu: who is signed in, the theme, the
// profile, the recap, the quiz again, the admin pages for admins, sign out. Just left of it is a
// slot where the daily picks' pill docks (DailyPicksGate), so it never covers a page;
// the pop-up itself and Back to top float over every page.
import { useEffect, useState, useSyncExternalStore } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../AuthContext.jsx'
import { useTheme } from '../theme.js'
import { DESTINATIONS, PHONE_QUERY, badgeText, isTextField } from '../shell.js'
import Avatar from './Avatar.jsx'
import BackToTop from './BackToTop.jsx'
import BrandMark from './BrandMark.jsx'
import { DailyPicksGate } from './DailyPicks.jsx'
import Dropdown from './Dropdown.jsx'
import Segmented from './Segmented.jsx'
import {
  BookmarkIcon, ChatIcon, CompassIcon, GearIcon, GridIcon, LogOutIcon, MoonIcon, PeopleIcon, ResetIcon, SlidersIcon, SparkleIcon,
  SunIcon, UserIcon,
} from './icons.jsx'
import '../styles/shell.css'

const ICONS = { compass: CompassIcon, grid: GridIcon, people: PeopleIcon, chat: ChatIcon, bookmark: BookmarkIcon }

const THEME_OPTIONS = [
  { value: 'dark', label: 'Dark', icon: <MoonIcon size={13} /> },
  { value: 'light', label: 'Light', icon: <SunIcon size={13} /> },
]

/** Whether a media query matches, following it as the window changes size. */
function useMediaQuery(query) {
  return useSyncExternalStore(
    (onChange) => {
      const list = window.matchMedia?.(query)
      list?.addEventListener?.('change', onChange)
      return () => list?.removeEventListener?.('change', onChange)
    },
    () => window.matchMedia?.(query).matches ?? false,
  )
}

/**
 * Puts data-typing on <html> while a text field has focus (shell.js isTextField), so on
 * phones the tab bar slides away and --tabbar-h drops to 0 (styles/shell.css): the keyboard
 * takes the bottom of the screen, and a composer pinned above the bar sits on it instead.
 * Read once focus has settled, so moving from one field to the next never flashes the bar.
 */
function useTypingFlag() {
  useEffect(() => {
    const root = document.documentElement
    let frame = 0
    const sync = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => root.toggleAttribute('data-typing', isTextField(document.activeElement)))
    }
    document.addEventListener('focusin', sync)
    document.addEventListener('focusout', sync)
    sync()
    return () => {
      cancelAnimationFrame(frame)
      document.removeEventListener('focusin', sync)
      document.removeEventListener('focusout', sync)
      root.removeAttribute('data-typing')
    }
  }, [])
}

/** The five destinations, as top-bar tabs (`tabbar` false) or the phone's tab bar. */
function MainNav({ tabbar, requests }) {
  const badge = badgeText(requests)
  return (
    <nav
      className={tabbar ? 'tabbar' : 'nav'}
      aria-label="Main"
      // Named so page changes leave the bar in place instead of fading it with the page.
      style={tabbar ? { viewTransitionName: 'tabbar' } : undefined}
    >
      {/* viewTransition: switching pages cross-fades, and tiles present on both glide. */}
      {DESTINATIONS.map(({ to, label, icon, end }) => {
        const Icon = ICONS[icon]
        const count = to === '/social' ? badge : null
        // The badge's number is drawn for the eye; the link's name says it in words.
        const name = count ? `${label}, ${requests === 1 ? '1 friend request' : `${requests} friend requests`}` : undefined
        return (
          <NavLink key={to} to={to} end={end} viewTransition aria-label={name} className={tabbar ? 'tabbar-link' : 'nav-link'}>
            {({ isActive }) => (
              <>
                {/* The active link's highlight is one named element (nav-pill), so moving
                    between pages slides it from tab to tab. */}
                {isActive && <span className="nav-pill" style={{ viewTransitionName: 'nav-pill' }} />}
                <span className="nav-icon">
                  <Icon size={tabbar ? 22 : 16} />
                  {count && tabbar && (
                    <span className="shell-badge shell-badge-dot" aria-hidden="true">
                      {count}
                    </span>
                  )}
                </span>
                <span className="nav-label">{label}</span>
                {count && !tabbar && (
                  <span className="shell-badge" aria-hidden="true">
                    {count}
                  </span>
                )}
              </>
            )}
          </NavLink>
        )
      })}
    </nav>
  )
}

/** The Settings menu. Links close it as they navigate; the theme switch keeps it open
 *  so the change can be seen. "Retake the quiz" is also on Profile; it is here too because
 *  this menu is where people look for their account's settings. */
function SettingsMenu({ session, signOut, current }) {
  const [theme, setTheme] = useTheme()
  const { pathname, search } = useLocation()
  const here = `${pathname}${search}`
  const label = (
    <>
      <GearIcon />
      <span className="topbar-settings-label">Settings</span>
    </>
  )
  return (
    <Dropdown
      label={label}
      ariaLabel="Settings"
      buttonClassName={`btn btn-ghost topbar-settings${current ? ' topbar-settings-current' : ''}`}
      align="right"
      menuClassName="settings-menu"
    >
      {(close) => (
        <>
          {/* The handle is the account's public name; the email is the login and stays
              in the tooltip. Accounts signed in before usernames existed have none until
              /me answers, so fall back to the email rather than showing nothing. */}
          <div className="menu-account" title={session.email}>
            <Avatar username={session.username ?? session.email} size={30} />
            <span className="menu-account-name">{session.username ? `@${session.username}` : session.email}</span>
          </div>
          <div className="menu-row">
            <span className="menu-row-label">Theme</span>
            <Segmented size="sm" ariaLabel="Theme" value={theme} onChange={setTheme} options={THEME_OPTIONS} />
          </div>
          <Link to="/profile" className="menu-item" onClick={close} viewTransition>
            <UserIcon size={15} />
            Profile
          </Link>
          {/* The month (or year) of events they went to, Wrapped-style (pages/Recap.jsx). */}
          <Link to="/recap" className="menu-item" onClick={close} viewTransition>
            <SparkleIcon size={15} />
            Your recap
          </Link>
          {/* The quiz again, prefilled from the saved answers; Finish comes back here. */}
          <Link to="/welcome" state={{ from: here }} className="menu-item" onClick={close}>
            <ResetIcon size={15} />
            Retake the quiz
          </Link>
          {/* Shown from the role /me reported. Hiding the link is a courtesy, not
              security: the backend refuses every /admin call from a non-admin. */}
          {session.role === 'admin' && (
            <Link to="/manage" className="menu-item" onClick={close} viewTransition>
              <SlidersIcon size={15} />
              Admin
            </Link>
          )}
          {/* Clearing the session makes RequireAuth redirect to /login by itself. */}
          <button
            type="button"
            className="menu-item menu-item-last"
            onClick={() => {
              close()
              signOut()
            }}
          >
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
  const { pathname } = useLocation()
  const phone = useMediaQuery(PHONE_QUERY)
  useTypingFlag()
  // Pages reached from Settings light its button instead of a tab.
  const inSettings = pathname === '/profile' || pathname === '/recap' || pathname.startsWith('/manage')
  // Where the picks' pill docks: known once the top bar is in the page.
  const [pillSlot, setPillSlot] = useState(null)

  return (
    <>
      {/* Named so view transitions leave it in place instead of fading it with the page. */}
      <header className="topbar" style={{ viewTransitionName: 'topbar' }}>
        <div className="topbar-inner">
          <Link to="/" className="brand" viewTransition>
            <BrandMark />
            <span>Yardbird</span>
          </Link>
          {!phone && <MainNav requests={session.incomingRequests} />}
          <div className="topbar-right">
            <div className="topbar-slot" ref={setPillSlot} />
            <SettingsMenu session={session} signOut={signOut} current={inSettings} />
          </div>
        </div>
      </header>
      <main className="page">
        <Outlet />
      </main>
      {phone && <MainNav tabbar requests={session.incomingRequests} />}
      <BackToTop />
      <DailyPicksGate pillSlot={pillSlot} />
    </>
  )
}
