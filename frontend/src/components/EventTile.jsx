// One row in Discover or My list: thumbnail left, date / title / organizer and place
// right, then a footer with badges and one action button.
//
// mode="discover" (default) shows the Must go shortcut; mode="mine" shows Remove. Both
// report the event's new state through onChange: the updated card, or null to remove it.
//
// Clicking anywhere on the tile opens the detail panel by adding ?event=<id> to the
// current URL. The title is the real link and is stretched over the tile with CSS; the
// button is lifted above it so it does not also open the panel.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import Thumbnail from './Thumbnail.jsx'
import { formatDateLine, prettySourceId } from '../format.js'
import { mustGo, removeFromList } from '../decisions.js'

export default function EventTile({ event, onChange, mode = 'discover', active = false }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  const organizer = event.organizer ?? prettySourceId(event.source_id)
  const where = [organizer, event.location_name].filter(Boolean).join(' · ')

  async function run(decision) {
    setBusy(true)
    setError(null)
    try {
      onChange(await decision(event)) // the page swaps in the updated event
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  let action = null
  if (mode === 'mine') {
    action = (
      <button type="button" className="btn btn-small btn-ghost" onClick={() => run(removeFromList)} disabled={busy}>
        {busy ? 'Removing…' : 'Remove'}
      </button>
    )
  } else if (event.rsvp_status !== 'going') {
    action = (
      <button type="button" className="btn btn-small" onClick={() => run(mustGo)} disabled={busy}>
        {busy ? 'Saving…' : 'Must go'}
      </button>
    )
  }

  return (
    <article className={`tile${active ? ' tile-active' : ''}`} aria-current={active || undefined}>
      <Thumbnail event={event} />
      <div className="tile-body">
        <p className="tile-date">{formatDateLine(event.start_time)}</p>
        <h3 className="tile-title">
          <Link to={`?event=${event.id}`} className="tile-link">
            {event.title}
          </Link>
        </h3>
        <p className="tile-where">{where}</p>
        <div className="tile-foot">
          {event.category && <span className={`badge badge-${event.category}`}>{event.category}</span>}
          {event.rsvp_status === 'going' && <span className="badge badge-going">Going</span>}
          {event.rsvp_status === 'interested' && <span className="badge badge-maybe">Maybe</span>}
          {error && <span className="error small">{error}</span>}
          {action}
        </div>
      </div>
    </article>
  )
}
