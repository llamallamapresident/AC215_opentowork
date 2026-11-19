// Catalog's map view: the events that pass the filters as pins, full-bleed and as tall as
// the screen allows (styles/map.css .map-view), so the wheel and a pinch can belong to
// the map (PlaceMap gestures="greedy") without ever trapping the page's scroll.
//
// The first view frames campus; when pins sit outside it, a note offers "Fit all". A slim
// bar counts the events the map cannot show (online, or with no known place) and opens
// them in a list (PlaceList). The map sends no implicit signals (spec D11).
import { useMemo, useRef, useState } from 'react'
import PlaceMap, { hasCoordinates } from '../PlaceMap.jsx'
import PlaceList from './PlaceList.jsx'
import { useNarrow } from './useNarrow.js'
import { eventPlace } from '../../format.js'

// The fit keeps the notes' side of the map clear (styles/map.css .map-overlays: two
// notes of 42px under the map's bottom centre on wide screens, at its top right on
// phones), so no pin starts out under them.
const NOTES_CLEAR = { wide: { bottom: 124 }, phone: { top: 112 } }

const isOnline = (event) => Boolean(eventPlace(event)?.online) || (event.general_tags ?? []).includes('virtual')

/** "12 online and 9 without a location aren't on the map"; `short` (phones, where the
 *  long one takes two lines of the map): "21 events aren't on the map". */
export function unplacedText(online, nowhere, short = false) {
  if (short && online && nowhere) return `${online + nowhere} events aren't on the map`
  if (online && nowhere) return `${online} online and ${nowhere} without a location aren't on the map`
  if (online) return online === 1 ? "1 online event isn't on the map" : `${online} online events aren't on the map`
  return nowhere === 1 ? "1 event without a location isn't on the map" : `${nowhere} events without a location aren't on the map`
}

/** `state`: 'loading' | 'error' | 'ready' (the feed's); `onRetry` asks for it again. */
export default function CatalogMap({ events, fitKey, onPick, onReset, canReset, state = 'ready', onRetry }) {
  const control = useRef(null)
  const [view, setView] = useState({ outside: 0, zoomedIn: false, popup: false })
  const [listOpen, setListOpen] = useState(false)
  const narrow = useNarrow()
  const { placed, online, nowhere } = useMemo(() => {
    const unplaced = events.filter((event) => !hasCoordinates(event))
    return {
      placed: events.filter(hasCoordinates),
      online: unplaced.filter(isOnline),
      nowhere: unplaced.filter((event) => !isOnline(event)),
    }
  }, [events])
  // Reported on every pan and zoom; unchanged values keep the same state, so no render.
  const onView = (next) =>
    setView((prev) => (prev.outside === next.outside && prev.zoomedIn === next.zoomedIn && prev.popup === next.popup ? prev : next))

  return (
    <div className="map-stage">
      <PlaceMap
        events={placed}
        onPick={onPick}
        gestures="greedy"
        frame="campus"
        fitKey={fitKey}
        controlRef={control}
        onView={onView}
        fitPadding={narrow ? NOTES_CLEAR.phone : NOTES_CLEAR.wide}
        className="map-canvas"
        label="Map of events. Scroll or pinch to zoom."
      />
      {state === 'loading' && (
        <div className="map-empty" role="status">
          <p>Loading events…</p>
        </div>
      )}
      {state === 'error' && (
        <div className="map-empty" role="alert">
          <p>Couldn't load events. Check your connection, then try again.</p>
          <button type="button" className="btn btn-small" onClick={onRetry}>
            Try again
          </button>
        </div>
      )}
      {state === 'ready' && placed.length === 0 && (
        <div className="map-empty" role="status">
          <p>{events.length === 0 ? 'No events match these filters.' : 'None of these events has a place on the map.'}</p>
          {canReset && (
            <button type="button" className="btn btn-small" onClick={onReset}>
              Reset filters
            </button>
          )}
        </div>
      )}
      {/* Out of the way while a popup is open: on a phone they would cover it. */}
      <div className="map-overlays" hidden={view.popup}>
        {view.outside > 0 && !view.zoomedIn && (
          <p className="map-note">
            {view.outside} more outside this view
            <button type="button" className="map-note-action" onClick={() => control.current?.fitAll()}>
              Fit all
            </button>
          </p>
        )}
        {online.length + nowhere.length > 0 && (
          <p className="map-note map-unplaced">
            {unplacedText(online.length, nowhere.length, narrow)}
            <button type="button" className="map-note-action" onClick={() => setListOpen(true)}>
              Show
            </button>
          </p>
        )}
      </div>
      <PlaceList
        open={listOpen}
        onClose={() => setListOpen(false)}
        online={online}
        nowhere={nowhere}
        onPick={(id) => {
          setListOpen(false)
          onPick(id)
        }}
      />
    </div>
  )
}
