// The moderation badges an AdminEvent carries: hidden, duplicate (linking to the
// original), edited (at least one override). Used by the list and the detail page.
import { Link } from 'react-router-dom'

export default function EventFlags({ event }) {
  const edited = Object.keys(event.overrides ?? {}).length > 0
  if (!event.hidden && event.duplicate_of === null && !edited) return null

  return (
    <span className="flags">
      {event.hidden && <span className="badge badge-hidden">hidden</span>}
      {event.duplicate_of !== null && (
        <Link to={`/manage/events/${event.duplicate_of}`} className="badge badge-duplicate">
          duplicate of #{event.duplicate_of}
        </Link>
      )}
      {edited && <span className="badge badge-edited">edited</span>}
    </span>
  )
}
