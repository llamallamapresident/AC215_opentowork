// /manage: every stored event, searchable and filterable, for moderation. The filters
// live in the URL query string, so a reload or a shared link keeps them and Back
// returns to the previous filters. Default: upcoming events, visible and hidden.
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '../../api.js'
import AdminNav from '../../components/AdminNav.jsx'
import EventFlags from './EventFlags.jsx'
import { formatDateLine, sourceLabel } from '../../format.js'

const PAGE_SIZE = 50
const LOW_CONFIDENCE = 0.8 // "low confidence only" means at most this

/** URL query -> the parameters GET /admin/events takes. Unset filters are undefined,
 *  which api.js leaves out of the request. */
function requestParams(params) {
  const visibility = params.get('visibility')
  return {
    q: params.get('q') || undefined,
    source_id: params.get('source') || undefined,
    hidden: visibility === 'hidden' ? true : visibility === 'visible' ? false : undefined,
    max_confidence: params.get('low') === '1' ? LOW_CONFIDENCE : undefined,
    include_past: params.get('past') === '1' ? true : undefined,
    limit: PAGE_SIZE,
    offset: Number(params.get('offset')) || 0,
  }
}

export default function AdminEvents() {
  const [params, setParams] = useSearchParams()
  const [page, setPage] = useState(null) // { events, total }; null while loading
  const [sources, setSources] = useState([])
  const [error, setError] = useState(null)
  const applied = params.get('q') ?? ''
  const [search, setSearch] = useState(applied) // typed, not yet applied

  const query = params.toString() // one string, so the effect re-runs on any filter change

  // The source filter's options. If this fails the select is just empty; the list still loads.
  useEffect(() => {
    api.adminListSources().then(setSources).catch(() => {})
  }, [])

  useEffect(() => setSearch(applied), [applied]) // Back changed ?q=: show it in the box

  useEffect(() => {
    let cancelled = false
    setPage(null)
    setError(null)
    api
      .adminListEvents(requestParams(new URLSearchParams(query)))
      .then((result) => !cancelled && setPage(result))
      .catch((err) => !cancelled && setError(err.message))
    return () => {
      cancelled = true
    }
  }, [query])

  // Change some filters. Any change other than paging itself goes back to the first page.
  function update(changes) {
    setParams((next) => {
      for (const [key, value] of Object.entries(changes)) {
        if (value) next.set(key, value)
        else next.delete(key)
      }
      if (!('offset' in changes)) next.delete('offset')
      return next
    })
  }

  const { offset } = requestParams(params)
  const total = page?.total ?? 0
  const last = Math.min(offset + PAGE_SIZE, total)
  const checkbox = (key) => ({
    type: 'checkbox',
    checked: params.get(key) === '1',
    onChange: (e) => update({ [key]: e.target.checked ? '1' : '' }),
  })

  return (
    <>
      <AdminNav />
      <div className="page-head">
        <h1>Events</h1>
        <Link to="/manage/new" className="btn btn-small">
          Add event
        </Link>
      </div>
      <p className="subtitle">Every stored event, soonest first. Open one to edit, hide, or mark it as a duplicate.</p>

      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault()
          update({ q: search.trim() })
        }}
      >
        <input
          type="search"
          aria-label="Search"
          placeholder="Search title or description"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <button type="submit" className="btn btn-small">
          Search
        </button>
        <select aria-label="Source" value={params.get('source') ?? ''} onChange={(e) => update({ source: e.target.value })}>
          <option value="">All sources</option>
          {sources.map((s) => (
            <option key={s.source_id} value={s.source_id}>
              {sourceLabel(s.source_id)} ({s.events})
            </option>
          ))}
        </select>
        <select
          aria-label="Visibility"
          value={params.get('visibility') ?? ''}
          onChange={(e) => update({ visibility: e.target.value })}
        >
          <option value="">Visible and hidden</option>
          <option value="visible">Visible only</option>
          <option value="hidden">Hidden only</option>
        </select>
        <label className="check">
          <input {...checkbox('past')} /> Include past
        </label>
        <label className="check">
          <input {...checkbox('low')} /> Low confidence only (at most {LOW_CONFIDENCE})
        </label>
      </form>

      {error && <p className="error">Could not load events: {error}</p>}
      {!page && !error && <p className="muted">Loading…</p>}
      {page && page.events.length === 0 && <div className="placeholder">No events match these filters.</div>}
      {page && page.events.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>When</th>
                <th>Title</th>
                <th>Source</th>
                <th className="num">Conf.</th>
                <th>Flags</th>
                <th className="num">Likes</th>
                <th className="num">Dislikes</th>
                <th className="num">RSVPs</th>
              </tr>
            </thead>
            <tbody>
              {page.events.map((event) => (
                <tr key={event.id}>
                  <td>{formatDateLine(event.start_time)}</td>
                  <td className="wrap">
                    <Link to={`/manage/events/${event.id}`}>{event.title}</Link>
                  </td>
                  <td title={event.source_id}>{sourceLabel(event.source_id)}</td>
                  <td className="num">{event.confidence === null ? '–' : event.confidence.toFixed(2)}</td>
                  <td>
                    <EventFlags event={event} />
                  </td>
                  <td className="num">{event.stats.likes}</td>
                  <td className="num">{event.stats.dislikes}</td>
                  <td className="num">{event.stats.rsvps}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {page && total > 0 && (
        <div className="pager">
          <span>
            {offset + 1}–{last} of {total}
          </span>
          <span className="spacer" />
          <button
            type="button"
            className="btn btn-small"
            disabled={offset === 0}
            onClick={() => update({ offset: offset > PAGE_SIZE ? String(offset - PAGE_SIZE) : '' })}
          >
            Previous
          </button>
          <button
            type="button"
            className="btn btn-small"
            disabled={last >= total}
            onClick={() => update({ offset: String(offset + PAGE_SIZE) })}
          >
            Next
          </button>
        </div>
      )}
    </>
  )
}
