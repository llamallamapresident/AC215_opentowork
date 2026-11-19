// The events the map cannot show, from the map view's "… aren't on the map · Show" bar:
// online events, and events whose place the extractor could not locate. A small sheet,
// soonest first; picking one opens its panel.
import { useId } from 'react'
import Modal, { ModalHeader } from '../Modal.jsx'
import { sourceLabel, whenShort } from '../../format.js'

function Group({ title, events, onPick }) {
  const id = useId()
  if (events.length === 0) return null
  return (
    <section className="map-list-group" aria-labelledby={id}>
      <h3 id={id} className="cat-sec-title">
        {title} <span className="cat-count">{events.length}</span>
      </h3>
      <ul className="map-list">
        {events.map((event) => (
          <li key={event.id}>
            <button type="button" className="map-list-item" onClick={() => onPick(event.id)}>
              <span className="map-list-when">{whenShort(event)}</span>
              <span className="map-list-title">{event.title}</span>
              <span className="map-list-where">{event.location_name || sourceLabel(event.source_id)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

const soonest = (list) => [...list].sort((a, b) => new Date(a.start_time) - new Date(b.start_time) || a.id - b.id)

export default function PlaceList({ open, onClose, online, nowhere, onPick }) {
  const titleId = useId()
  return (
    <Modal open={open} onClose={onClose} variant="sheet" labelledBy={titleId} className="map-list-sheet">
      <ModalHeader title="Not on the map" id={titleId} onClose={onClose} />
      <div className="modal-body">
        <Group title="Online" events={soonest(online)} onPick={onPick} />
        <Group title="No location given" events={soonest(nowhere)} onPick={onPick} />
      </div>
    </Modal>
  )
}
