// An event's art (EventArt.jsx) in the two shapes lists and the panel use:
// - a square `size` pixels wide (Catalog's tiles, Saved's rows): the photo cropped to
//   fill it, else the category's icon on its colors;
// - `banner`, the event panel's header, as wide as the panel: the photo whole over a
//   blurred copy of itself (2:1), else a shorter strip of the art with the date (3:1),
//   so the facts still start on a phone's first screen.
import EventArt from './EventArt.jsx'

export default function Thumbnail({ event, size = 96, banner = false }) {
  if (banner) return <EventArt event={event} className="art-banner" />
  return <EventArt event={event} fit="cover" className="art-square" style={{ width: size, height: size }} />
}
