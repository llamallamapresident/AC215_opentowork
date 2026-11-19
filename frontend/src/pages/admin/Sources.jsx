// /manage/sources: one row per source_id, with counts and when it last delivered. A
// source whose "last extracted" stops moving has silently broken; that is what this
// page is for. The source name filters the events list.
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../../api.js'
import AdminNav from '../../components/AdminNav.jsx'
import { formatDateLine, sourceLabel } from '../../format.js'

export default function AdminSources() {
  const [sources, setSources] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    api.adminListSources().then(setSources).catch((err) => setError(err.message))
  }, [])

  return (
    <>
      <AdminNav />
      <h1>Sources</h1>
      <p className="subtitle">What each source has delivered. Click one to see its events.</p>

      {error && <p className="error">Could not load sources: {error}</p>}
      {!sources && !error && <p className="muted">Loading…</p>}
      {sources && sources.length === 0 && <div className="placeholder">No events stored yet.</div>}
      {sources && sources.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Source</th>
                <th className="num">Events</th>
                <th className="num">Upcoming</th>
                <th className="num">Hidden</th>
                <th className="num">Duplicates</th>
                <th className="num">Edited</th>
                <th>Last extracted</th>
                <th className="num">Avg. confidence</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((s) => (
                <tr key={s.source_id}>
                  <td>
                    {/* The name people see, with the id the extractor and the filters use. */}
                    <Link to={`/manage?source=${encodeURIComponent(s.source_id)}&past=1`}>{sourceLabel(s.source_id)}</Link>
                    <div className="table-sub">{s.source_id}</div>
                  </td>
                  <td className="num">{s.events}</td>
                  <td className="num">{s.upcoming}</td>
                  <td className="num">{s.hidden}</td>
                  <td className="num">{s.duplicates}</td>
                  <td className="num">{s.edited}</td>
                  <td>{s.last_extracted_at ? formatDateLine(s.last_extracted_at) : '–'}</td>
                  <td className="num">{s.avg_confidence === null ? '–' : s.avg_confidence.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
