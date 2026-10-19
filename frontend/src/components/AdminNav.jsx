// The tab row at the top of every admin page. The Events tab also counts as current on
// an event's own page (/manage/events/:id), which NavLink's prefix match would not do
// for "/manage" without matching every other tab too.
import { NavLink, useLocation } from 'react-router-dom'

export default function AdminNav() {
  const { pathname } = useLocation()
  const onEvents = pathname === '/manage' || pathname.startsWith('/manage/events/')

  return (
    <nav className="subnav" aria-label="Admin pages">
      <NavLink to="/manage" className={() => (onEvents ? 'active' : undefined)}>
        Events
      </NavLink>
      <NavLink to="/manage/new">Add event</NavLink>
      <NavLink to="/manage/sources">Sources</NavLink>
      <NavLink to="/manage/users">Users</NavLink>
    </nav>
  )
}
