// The tab row at the top of every admin page. The Events tab also counts as current on
// an event's own page (/admin/events/:id), which NavLink's prefix match would not do
// for "/admin" without matching every other tab too.
import { NavLink, useLocation } from 'react-router-dom'

export default function AdminNav() {
  const { pathname } = useLocation()
  const onEvents = pathname === '/admin' || pathname.startsWith('/admin/events/')

  return (
    <nav className="subnav" aria-label="Admin pages">
      <NavLink to="/admin" className={() => (onEvents ? 'active' : undefined)}>
        Events
      </NavLink>
      <NavLink to="/admin/new">Add event</NavLink>
      <NavLink to="/admin/sources">Sources</NavLink>
      <NavLink to="/admin/users">Users</NavLink>
    </nav>
  )
}
