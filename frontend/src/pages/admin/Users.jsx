// /manage/users: every account and its role. Changing the select calls the backend at
// once. Your own row is locked: the backend refuses an admin demoting themselves (409),
// so nobody can lock everyone out, and there is no point offering it.
import { useEffect, useState } from 'react'
import api from '../../api.js'
import AdminNav from '../../components/AdminNav.jsx'

export default function AdminUsers() {
  const [users, setUsers] = useState(null)
  const [me, setMe] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(null) // id of the row whose change is in flight
  const [rowErrors, setRowErrors] = useState({}) // id -> message

  useEffect(() => {
    Promise.all([api.adminListUsers(), api.getMe()])
      .then(([list, self]) => {
        setUsers(list)
        setMe(self)
      })
      .catch((err) => setError(err.message))
  }, [])

  async function changeRole(user, role) {
    setBusy(user.id)
    setRowErrors((errors) => ({ ...errors, [user.id]: null }))
    try {
      const updated = await api.adminSetRole(user.id, role)
      setUsers((list) => list.map((u) => (u.id === updated.id ? updated : u)))
    } catch (err) {
      // The select is bound to the stored role, so it springs back by itself.
      setRowErrors((errors) => ({ ...errors, [user.id]: err.message }))
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <AdminNav />
      <h1>Users</h1>
      <p className="subtitle">Every account, oldest first. Admins see this area; users see the feed.</p>

      {error && <p className="error">Could not load users: {error}</p>}
      {!users && !error && <p className="muted">Loading…</p>}
      {users && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th className="num">Id</th>
                <th>Email</th>
                <th>Role</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => {
                const self = me?.id === user.id
                return (
                  <tr key={user.id}>
                    <td className="num">{user.id}</td>
                    <td>
                      {user.email}
                      {self && <span className="muted"> (you)</span>}
                    </td>
                    <td>
                      <select
                        aria-label={`Role of ${user.email}`}
                        value={user.role}
                        disabled={self || busy === user.id}
                        onChange={(e) => changeRole(user, e.target.value)}
                      >
                        <option value="user">User</option>
                        <option value="admin">Admin</option>
                      </select>
                      {rowErrors[user.id] && <span className="error small"> {rowErrors[user.id]}</span>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
