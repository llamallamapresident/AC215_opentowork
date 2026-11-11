// Friends: search by username, the people who asked you, and the ones you are
// connected to. Friendship is mutual (backend: migration 0020), so adding someone
// sends a request and nothing is shared until they accept.
//
// One quirk worth knowing: "Add" on someone who has already asked you accepts
// instead of sending a second request, because that is what the button means
// there. The backend decides which happened and says so; this page just reloads.
import { useCallback, useEffect, useState } from 'react'
import api from '../api.js'

/** Everything this page shows, reloaded together after any change. */
function useFriendData() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  const reload = useCallback(async () => {
    try {
      const [friends, requests] = await Promise.all([api.getFriends(), api.getFriendRequests()])
      setData({ friends, ...requests })
      setError(null)
    } catch (err) {
      setError(err.message)
    }
  }, [])

  useEffect(() => {
    reload()
  }, [reload])

  return { data, error, reload }
}

function PersonRow({ username, children }) {
  return (
    <li className="person-row">
      <span className="person-name">{username}</span>
      <span className="person-actions">{children}</span>
    </li>
  )
}

export default function Friends() {
  const { data, error, reload } = useFriendData()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null) // null until a search has run
  const [busy, setBusy] = useState(null) // the username being acted on
  const [actionError, setActionError] = useState(null)

  async function search(event) {
    event.preventDefault()
    const q = query.trim().toLowerCase()
    if (!q) return setResults(null)
    try {
      setResults(await api.searchUsers(q))
      setActionError(null)
    } catch (err) {
      setActionError(err.message)
    }
  }

  /** Run one call, then reload both the lists and the open search. */
  async function act(username, call) {
    setBusy(username)
    setActionError(null)
    try {
      await call()
      await reload()
      if (results) setResults(await api.searchUsers(query.trim().toLowerCase()))
    } catch (err) {
      setActionError(err.message)
    } finally {
      setBusy(null)
    }
  }

  const add = (username) => act(username, () => api.addFriend(username))
  const remove = (username) => act(username, () => api.removeFriend(username))

  return (
    <>
      <div className="page-head">
        <div style={{ viewTransitionName: 'page-title-friends', viewTransitionClass: 'page-title' }}>
          <h1>Friends</h1>
          <p className="subtitle">Find people by username. They have to accept before you are connected.</p>
        </div>
      </div>

      <form className="friend-search" onSubmit={search}>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by username"
          aria-label="Search by username"
          maxLength={20}
        />
        <button type="submit" className="btn btn-primary">Search</button>
      </form>

      {actionError && <p className="form-error">{actionError}</p>}
      {error && <p className="error">{error}</p>}

      {results !== null && (
        <section className="profile-section">
          <h2>Results</h2>
          {results.length === 0 && <p className="muted">Nobody by that name.</p>}
          <ul className="person-list">
            {results.map((person) => (
              <PersonRow key={person.username} username={person.username}>
                {person.friendship === 'accepted' && <span className="muted">Friends</span>}
                {person.friendship === 'pending' && person.direction === 'outgoing' && (
                  <>
                    <span className="muted">Asked</span>
                    <button type="button" className="btn btn-small btn-ghost" disabled={busy === person.username}
                            onClick={() => remove(person.username)}>Cancel</button>
                  </>
                )}
                {person.friendship === 'pending' && person.direction === 'incoming' && (
                  <button type="button" className="btn btn-small" disabled={busy === person.username}
                          onClick={() => add(person.username)}>Accept</button>
                )}
                {person.friendship === 'none' && (
                  <button type="button" className="btn btn-small" disabled={busy === person.username}
                          onClick={() => add(person.username)}>Add</button>
                )}
              </PersonRow>
            ))}
          </ul>
        </section>
      )}

      {!data && !error && <p className="loading">Loading…</p>}

      {data && data.incoming.length > 0 && (
        <section className="profile-section">
          <h2>Wants to be friends</h2>
          <ul className="person-list">
            {data.incoming.map((person) => (
              <PersonRow key={person.username} username={person.username}>
                <button type="button" className="btn btn-small" disabled={busy === person.username}
                        onClick={() => add(person.username)}>Accept</button>
                <button type="button" className="btn btn-small btn-ghost" disabled={busy === person.username}
                        onClick={() => remove(person.username)}>Decline</button>
              </PersonRow>
            ))}
          </ul>
        </section>
      )}

      {data && data.outgoing.length > 0 && (
        <section className="profile-section">
          <h2>Waiting on them</h2>
          <ul className="person-list">
            {data.outgoing.map((person) => (
              <PersonRow key={person.username} username={person.username}>
                <button type="button" className="btn btn-small btn-ghost" disabled={busy === person.username}
                        onClick={() => remove(person.username)}>Cancel</button>
              </PersonRow>
            ))}
          </ul>
        </section>
      )}

      {data && (
        <section className="profile-section">
          <h2>Your friends</h2>
          {data.friends.length === 0 && (
            <p className="muted">Nobody yet. Search for a username above.</p>
          )}
          <ul className="person-list">
            {data.friends.map((person) => (
              <PersonRow key={person.username} username={person.username}>
                <button type="button" className="btn btn-small btn-ghost" disabled={busy === person.username}
                        onClick={() => remove(person.username)}>Remove</button>
              </PersonRow>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
