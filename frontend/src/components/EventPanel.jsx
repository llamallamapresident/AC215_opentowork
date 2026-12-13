// The event detail panel (DESIGN.md "Event detail"), in two forms:
// - `split` (Catalog, the default): on wide screens a column to the right of the list,
//   which stays visible and scrollable beside it; the page lays the two out with .split
//   (styles.css). Under 900px there is no room for a column, and it is the overlay's
//   sheet instead, so an event looks and closes the same on every page of a phone.
// - `overlay` (Discover, Social, Chat): a sheet over the page (Modal), from the right on
//   wide screens and from the bottom on phones, for pages with no room for a column.
//   It takes `open` too, so it can animate out after ?event= is gone.
// Which event is open lives in the URL as ?event=<id>, so Back closes it. The link it
// copies is always Catalog's (/catalog?event=<id>), which finds any upcoming event: a
// friend sent /social?event=12 would look for it in their own plans and not find it.
//
// The page owns the list of events. It hands the open one in as `event`, gets
// `onChange(next)` when a decision changes it (null means "remove it"), and `onClose()`
// when the panel should go away. Opening it is a `detail` signal on `signalSurface`
// ('panel'); null sends none (chat cards and the daily picks send no implicit signals).
//
// I'll go is styles.css .btn-go, its one look everywhere. The decision buttons need no
// heading (each says what it does); their box is a group named "Your plans for this
// event" for screen readers. The panel reads top down: the title beside a small square of
// the event's art, when, where, then the decisions in one row (I'll go, Maybe, the heart,
// and Not for me as a quiet link), then what it is about, who is going, the map, the
// tags and where it was listed. Copy link and the three calendars sit in the bar's ⋯
// menu, beside Event page ↗. In the sheet, a compact bar (I'll go, Maybe, the heart)
// stays pinned to the sheet's bottom while those buttons are out of view, and slides
// away once they scroll in (PanelContent `quickBar`).
import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import Modal, { isModalOpen } from './Modal.jsx'
import Dropdown from './Dropdown.jsx'
import Thumbnail from './Thumbnail.jsx'
import FriendsGoing from './FriendsGoing.jsx'
import PlaceMap, { hasCoordinates } from './PlaceMap.jsx'
import { celebrate } from '../celebrate.js'
import {
  AppleIcon, CheckIcon, CloseIcon, CopyIcon, DotsIcon as MoreIcon, GoogleCalendarIcon, HeartIcon, NotForMeIcon, OutlookIcon,
  PeopleIcon, PinIcon, StarIcon,
} from './icons.jsx'
import { mustGo, mightGo, notForMe, toggleInterest, undoMightGo, undoMustGo, undoNotForMe } from '../decisions.js'
import { recordSignal } from '../signals.js'
import {
  DECISION_LABELS,
  categoryLabel,
  eventPlace,
  eventSpan,
  formatDuration,
  formatWhenLong,
  googleCalendarUrl,
  hostOf,
  icsDataUrl,
  icsFileName,
  isRecurring,
  monthDay,
  outlookCalendarUrl,
  prettyTag,
  sourceLabel,
  tagGroup,
  tagLabel,
  underWay,
} from '../format.js'

// Below this width the split panel is a sheet over the list instead of a column beside
// it. Keep in step with the @media rules for .split in styles.css.
const NARROW = '(max-width: 899px)'

/** Words for a decision that did not save. api.js already words a lost connection and
 *  a server fault; the rest are said here, never as the backend's own text. */
export function decisionError(err) {
  const status = err?.status
  if (status === 404) return "This event isn't listed anymore."
  if (status === 429) return 'Too many changes at once. Wait a moment, then try again.'
  if (status === 0 || status >= 500) return err.message
  return "Couldn't save that. Try again."
}

/** Reads ?event=<id> and finds it in `events`. Pages call this and render <EventPanel>.
 *  `id` is the number asked for, even when `events` does not hold it. */
export function useOpenEvent(events) {
  const [params, setParams] = useSearchParams()
  const isOpen = params.has('event')
  const id = Number(params.get('event'))
  const event = (isOpen && events?.find((e) => e.id === id)) || null

  const close = useCallback(() => {
    // replace: true so closing does not add a history entry that Back would reopen.
    // viewTransition: the panel slides out and the list glides back to full width.
    setParams(
      (next) => {
        next.delete('event')
        return next
      },
      { replace: true, viewTransition: true },
    )
  }, [setParams])

  return { isOpen, id: isOpen ? id : null, event, close }
}

/** The address an event is shared by. Catalog resolves ?event= against every upcoming
 *  event, whatever its filters, so the link works for anyone signed in. */
export function eventLink(id, origin = window.location.origin) {
  return `${origin}/catalog?event=${id}`
}

/** Text to the clipboard. Falls back to a hidden textarea and the copy command where
 *  the Clipboard API is missing or refused (plain http, an old browser); `near` is where
 *  that textarea goes: inside a dialog, so its focus trap does not pull focus away. */
async function copyText(text, near) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none'
    ;(near ?? document.body).appendChild(area)
    area.select()
    let ok
    try {
      ok = document.execCommand('copy')
    } catch {
      ok = false
    }
    area.remove()
    return ok
  }
}

// The words the date line already says, so they are not repeated as chips.
const SAID_BY_THE_DATE = new Set(['multi-day', 'all-day'])

/** The chips under the facts: the taxonomy's labels (the subcategories, then the general
 *  tags, without the timing ones the date already says) when the event has been tagged,
 *  else the extractor's tags. */
function panelTags(event) {
  const tagged = [...(event.subcategories ?? []), ...(event.general_tags ?? []).filter((slug) => tagGroup(slug) !== 'timing')]
  if (tagged.length > 0) return [...new Set(tagged)].map((slug) => ({ key: slug, label: tagLabel(slug) }))
  return (event.tags ?? []).filter((tag) => !SAID_BY_THE_DATE.has(tag)).map((tag) => ({ key: tag, label: prettyTag(tag) }))
}

const L = DECISION_LABELS

/** Whether a media query matches, kept current as the window changes size. */
function useMedia(query) {
  return useSyncExternalStore(
    (notify) => {
      const list = window.matchMedia?.(query)
      list?.addEventListener?.('change', notify)
      return () => list?.removeEventListener?.('change', notify)
    },
    () => window.matchMedia?.(query).matches ?? false,
    () => false,
  )
}

export default function EventPanel({ event, onChange, onClose, variant = 'split', open = true, signalSurface = 'panel' }) {
  // Under 900px the column has no room beside the list: the split panel is the sheet.
  const narrow = useMedia(NARROW)
  const overlay = variant === 'overlay' || narrow
  const titleId = useId()
  const [params] = useSearchParams()
  const { pathname } = useLocation()
  const [busy, setBusy] = useState(null) // which decision is in flight
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(null) // 'ok' | 'failed' | null, briefly
  const barRef = useRef(null)
  const columnRef = useRef(null)
  const opener = useRef(null)

  // Implicit signals: opening the panel is a `detail`, following the event's own page
  // or its map is a `link` (signals.js). Once per event while the panel stays open.
  const shown = Boolean(event) && (!overlay || open)
  useEffect(() => {
    if (shown && signalSurface) recordSignal({ event_id: event.id, kind: 'detail', surface: signalSurface })
  }, [event?.id, shown]) // eslint-disable-line react-hooks/exhaustive-deps
  const linkSignal = () => event && signalSurface && recordSignal({ event_id: event.id, kind: 'link', surface: signalSurface })

  // A new event starts clean: no error or "Copied" left over from the last one.
  useEffect(() => {
    setError(null)
    setCopied(null)
  }, [event?.id])

  // The column's own Escape (the sheet's is the Modal's). The list beside it stays
  // usable, so nothing locks. A dialog over the page or an open menu takes Escape first.
  useEffect(() => {
    if (overlay) return undefined
    const onKey = (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented || isModalOpen() || document.querySelector('.dropdown-open')) return
      onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, overlay])

  // The column comes after the whole list in the page, so an event opened from a tile
  // takes the focus into the column (as the sheet does): the keyboard reads on from its
  // Close button instead of through every tile left, and a screen reader hears the
  // event's title. Each event starts at its top. Closing hands focus back to the tile.
  useEffect(() => {
    const column = columnRef.current
    if (overlay || !event || !column) return
    column.scrollTop = 0
    const active = document.activeElement
    if (active && active !== document.body && !column.contains(active)) opener.current = active
    if (!column.contains(active)) column.focus({ preventScroll: true })
  }, [event?.id, overlay]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(
    () => () => {
      const back = opener.current
      // After the commit that removed the column, where focus has fallen to <body>.
      queueMicrotask(() => {
        const now = document.activeElement
        if (back?.isConnected && (!now || now === document.body)) back.focus({ preventScroll: true })
      })
    },
    [],
  )

  useEffect(() => {
    if (!copied) return undefined
    const timer = setTimeout(() => setCopied(null), copied === 'ok' ? 1500 : 3000)
    return () => clearTimeout(timer)
  }, [copied])

  // `from`: the button to burst confetti from once it is saved, as `kind` (celebrate.js).
  async function decide(key, fn, from = null) {
    setBusy(key)
    setError(null)
    try {
      const next = await fn(event)
      onChange(next)
      if (from) celebrate(from, key)
      if (next === null) onClose() // removed from the list: nothing left to show
    } catch (err) {
      setError(decisionError(err))
    } finally {
      setBusy(null)
    }
  }

  // Flips at once, and back if the call fails, like the tile's heart.
  async function interest() {
    setError(null)
    onChange({ ...event, liked: !event.liked })
    try {
      await toggleInterest(event)
    } catch (err) {
      onChange(event)
      setError(decisionError(err))
    }
  }

  async function copyLink() {
    setCopied((await copyText(eventLink(event.id), barRef.current)) ? 'ok' : 'failed')
  }

  // The bar keeps the event page in sight and puts the rest (the link to share, the three
  // calendars) in one menu, so the panel's own content starts with the event.
  const links = event && (
    <>
      {event.source_url && (
        <a className="btn btn-small" href={event.source_url} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
          Event page ↗
        </a>
      )}
      <Dropdown label={<MoreIcon size={16} />} ariaLabel="Share or add to calendar" buttonClassName="btn btn-small panel-more" align="right" menuClassName="panel-menu">
        {(close) => (
          <>
            {/* Copying keeps the menu open, so "Copied" can be seen. */}
            <button type="button" className="menu-item" onClick={copyLink}>
              {copied === 'ok' ? <CheckIcon size={14} /> : <CopyIcon size={14} />}
              {copied === 'ok' ? 'Copied' : copied === 'failed' ? "Couldn't copy" : 'Copy link'}
            </button>
            <p className="menu-heading">Add to calendar</p>
            <a className="menu-item" href={googleCalendarUrl(event)} target="_blank" rel="noopener noreferrer" onClick={close}>
              <GoogleCalendarIcon />
              Google Calendar
            </a>
            <a className="menu-item" href={outlookCalendarUrl(event)} target="_blank" rel="noopener noreferrer" onClick={close}>
              <OutlookIcon />
              Outlook
            </a>
            {/* A file: Apple Calendar on iPhone and Mac opens it, as does any other calendar app. */}
            <a className="menu-item menu-item-last" href={icsDataUrl(event)} download={icsFileName(event)} onClick={close}>
              <AppleIcon />
              Apple / iOS (.ics)
            </a>
          </>
        )}
      </Dropdown>
    </>
  )
  // The split panel closes from its left end, toward the list; the sheet from its top
  // right corner, where a dialog's close button is looked for.
  const bar = (
    <div className="panel-bar" ref={barRef}>
      {overlay ? (
        <>
          {links}
          <span className="spacer" />
          <button type="button" className="icon-btn panel-close" onClick={onClose} aria-label="Close event details" title="Close">
            <CloseIcon size={16} />
          </button>
        </>
      ) : (
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} aria-label="Close event details">
            <CloseIcon size={14} />
            Close
          </button>
          <span className="spacer" />
          {links}
        </>
      )}
      <span className="sr-only" role="status">
        {copied === 'ok' ? 'Link copied' : copied === 'failed' ? 'Could not copy the link' : ''}
      </span>
    </div>
  )

  const content = event ? (
    <PanelContent
      event={event}
      titleId={titleId}
      busy={busy}
      error={error}
      decide={decide}
      interest={interest}
      linkSignal={linkSignal}
      quickBar={overlay}
    />
  ) : (
    <div className="placeholder panel-missing">
      <p id={titleId} className="panel-missing-title">
        This event isn't in the list anymore.
      </p>
      <p className="muted small">It may have ended, or been taken down by its organizer.</p>
      {/* Catalog looks in every upcoming event, not just this page's list. Not offered on
          Catalog itself (its map view opens this overlay), where it would only reload. */}
      {overlay && params.get('event') && pathname !== '/catalog' && (
        <Link className="btn btn-small" to={`/catalog?event=${encodeURIComponent(params.get('event'))}`}>
          Look for it in Catalog
        </Link>
      )}
    </div>
  )

  if (overlay) {
    return (
      <Modal open={open} onClose={onClose} variant="sheet" labelledBy={titleId} className="panel-sheet">
        {bar}
        {content}
      </Modal>
    )
  }

  // A column beside the list, which stays usable: a dialog that is not modal.
  return (
    <aside
      ref={columnRef}
      className="panel"
      role="dialog"
      aria-modal="false"
      aria-labelledby={titleId}
      tabIndex={-1}
      style={{ viewTransitionName: 'event-panel' }}
    >
      {bar}
      {content}
    </aside>
  )
}

/** Everything about one event, below the bar. Keyed by event, so switching events while
 *  the panel is open replays the fade-in. */
function PanelContent({ event, titleId, busy, error, decide, interest, linkSignal, quickBar = false }) {
  const going = event.rsvp_status === 'going'
  const dismissed = Boolean(event.dismissed) // Not for me, until the user leaves the page
  const interested = event.rsvp_status === 'interested'
  const organizer = event.organizer ?? sourceLabel(event.source_id)
  const { month, day } = monthDay(event.start_time)
  const place = eventPlace(event)
  const span = eventSpan(event)
  const when = formatWhenLong(event)
  const live = underWay(event)
  const recurring = !span.multiDay && isRecurring(event)
  const tags = panelTags(event)
  const flags = new Set([...(event.tags ?? []), ...(event.general_tags ?? [])])
  const friends = event.friends_going ?? []
  let signUp = "The organizer doesn't say whether you need to sign up. Check the event page."
  if (event.rsvp_url) signUp = `RSVP required. ${L.going.action} opens the sign-up page in a new tab.`
  else if (flags.has('registration-required')) signUp = 'Registration required. See the event page to sign up.'
  else if (flags.has('walk-in')) signUp = 'Walk-ins welcome. No sign-up needed.'

  // The sheet's quick bar shows while the decision buttons are out of view (less a margin
  // the bar's height, so buttons hidden behind the bar count as out of view).
  const choicesRef = useRef(null)
  const [choicesInView, setChoicesInView] = useState(true)
  useEffect(() => {
    const el = choicesRef.current
    if (!quickBar || !el || typeof IntersectionObserver === 'undefined') return undefined
    const watch = new IntersectionObserver(([entry]) => setChoicesInView(entry.isIntersecting), { rootMargin: '0px 0px -76px 0px' })
    watch.observe(el)
    return () => watch.disconnect()
  }, [quickBar])
  const showQuick = quickBar && !choicesInView

  const goClick = (e) => (going ? decide('going', undoMustGo) : decide('going', mustGo, e.currentTarget))
  const goLabel = going ? L.going.state : busy === 'going' ? 'Saving…' : event.rsvp_url ? `${L.going.action} · RSVP ↗` : L.going.action
  const maybeClick = (e) => (interested ? decide('interested', undoMightGo) : decide('interested', mightGo, e.currentTarget))
  const maybeLabel = interested ? L.interested.state : busy === 'interested' ? 'Saving…' : L.interested.action

  return (
    <div className="panel-content" key={event.id}>
      {/* The art as a small square beside the title: the date is said once, in the facts
          below, not also baked into a banner over them. */}
      <div className="panel-head">
        <Thumbnail event={event} size={72} />
        <div className="panel-head-text">
          {(event.category || span.multiDay || recurring) && (
            <p className="panel-label">
              {event.category && <span className={`badge badge-${event.category}`}>{categoryLabel(event.category)}</span>}
              {span.multiDay && <span className="badge badge-multiday">Multi-day · {formatDuration(span.days)}</span>}
              {recurring && <span className="badge badge-recurring">Recurring</span>}
            </p>
          )}
          <h2 id={titleId}>{event.title}</h2>
          <p className="panel-organizer">{organizer}</p>
        </div>
      </div>

      <div className="fact">
        <div className="fact-icon">
          <span>{month}</span>
          <strong>{day}</strong>
        </div>
        <div>
          <div className="fact-main">{when.main}</div>
          <div className="fact-sub">{when.sub}</div>
          {live && live !== 'Ended' && (
            <div className="fact-sub">
              <span className="live">{live}</span>
            </div>
          )}
        </div>
      </div>

      {place && (
        <div className="fact">
          <div className="fact-icon">
            <PinIcon size={18} />
          </div>
          {/* The place is a link: a venue to Google Maps, an online event to its page. */}
          <div>
            {place.href ? (
              <a className="fact-main" href={place.href} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
                {place.name} ↗
              </a>
            ) : (
              <div className="fact-main">{place.name}</div>
            )}
            {place.address && (
              <a className="fact-sub" href={place.href} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
                {place.address}
              </a>
            )}
            {place.online && place.href && <span className="fact-sub">Join details on the event page</span>}
            {!place.online && place.href && !place.address && <span className="fact-sub">Open in Google Maps</span>}
          </div>
        </div>
      )}

      {/* The decisions, right under when and where, in one row: I'll go and Maybe, the
          heart, and Not for me as a quiet link at the end. What each one does is in its
          tooltip. Neither the heart nor Not for me adds the event to the user's plans. */}
      <div className="decision-box" role="group" aria-label="Your plans for this event">
        <div className="decision-buttons" ref={choicesRef}>
          <button
            type="button"
            className={`btn btn-go${going ? ' on' : ''}`}
            aria-pressed={going}
            title={going ? 'Press again to undo' : undefined}
            disabled={busy !== null || dismissed}
            onClick={goClick}
          >
            {going && <CheckIcon size={14} />}
            {goLabel}
          </button>
          <button
            type="button"
            className={`btn btn-maybe${interested ? ' on' : ''}`}
            aria-pressed={interested}
            title={interested ? 'Press again to undo' : undefined}
            disabled={busy !== null || dismissed}
            onClick={maybeClick}
          >
            {interested && <StarIcon size={13} />}
            {maybeLabel}
          </button>
          <button
            type="button"
            className={`icon-btn heart decision-heart${event.liked ? ' on' : ''}`}
            aria-pressed={Boolean(event.liked)}
            aria-label={L.liked.action}
            title={event.liked ? `${L.liked.state}. Press again to take it back.` : `${L.liked.action}: more like this in your feed`}
            disabled={dismissed}
            onClick={interest}
          >
            <HeartIcon filled={event.liked} />
          </button>
          <span className="spacer" />
          {/* Not for me does not hide the event at once: it stays until the user leaves
              the page, and pressing it again undoes it. */}
          <button
            type="button"
            className={`link-button not-for-me-link${dismissed ? ' on' : ''}`}
            aria-pressed={dismissed}
            title={dismissed ? 'Hidden from your feed. Press again to undo.' : 'Hide it and see fewer like it'}
            disabled={busy !== null}
            onClick={() => decide('hide', dismissed ? undoNotForMe : notForMe)}
          >
            <NotForMeIcon size={13} />
            {dismissed ? `${L.dismissed.state} · Undo` : L.dismissed.action}
          </button>
        </div>
        <p className="decision-note">{signUp}</p>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
      </div>

      {event.why_for_you && (
        <section className="section">
          <h3>Why you should come</h3>
          <p>{event.why_for_you}</p>
        </section>
      )}

      {event.description && (
        <section className="section">
          <h3>About</h3>
          <p>{event.description}</p>
        </section>
      )}

      {event.audience && (
        <section className="section">
          <h3>Who should come</h3>
          <p>{event.audience}</p>
        </section>
      )}

      {/* Who is going. The headcount is hidden at zero: "0 going" reads as a warning, and
          a brand new event having nobody yet is not news. Friends come with faces: "maya
          and 2 friends going" is the line people act on, the headcount its context. */}
      {(event.going_count > 0 || friends.length > 0) && (
        <div className="fact">
          <div className="fact-icon">
            <PeopleIcon size={18} />
          </div>
          <div className="fact-people">
            {event.going_count > 0 && (
              <div className="fact-main">
                {event.going_count} {event.going_count === 1 ? 'person' : 'people'} going
                {going && <span className="fact-you">, including you</span>}
              </div>
            )}
            <FriendsGoing event={event} />
          </div>
        </div>
      )}

      {/* A small map, only when the extractor found the place's coordinates (geocode.py). */}
      {place && !place.online && hasCoordinates(event) && <PlaceMap events={[event]} className="place-map-panel" />}

      {tags.length > 0 && (
        <ul className="tags" aria-label="Tags">
          {tags.map((tag) => (
            <li key={tag.key} className="tag">
              {tag.label}
            </li>
          ))}
        </ul>
      )}

      {/* Where it was listed, in one line (the bar's Event page ↗ opens the same page). */}
      {event.source_url && (
        <p className="panel-source">
          Listed by{' '}
          <a href={event.source_url} target="_blank" rel="noopener noreferrer" onClick={linkSignal}>
            {sourceLabel(event.source_id)} ↗
          </a>
          <span className="panel-source-host"> · {hostOf(event.source_url)}</span>
        </p>
      )}

      {/* The sheet's quick bar: last in the content and sticky to the bottom, so it rides
          the sheet's bottom edge until the end is reached. Out of the way (and of the Tab
          order) while the decision buttons are on screen. The same handlers as the box above. */}
      {quickBar && !dismissed && (
        <div className={`panel-quick${showQuick ? '' : ' panel-quick-away'}`} aria-hidden={!showQuick || undefined} inert={!showQuick || undefined}>
          {error && <p className="panel-quick-error">{error}</p>}
          <div className="panel-quick-row">
            <button type="button" className={`btn btn-go${going ? ' on' : ''}`} aria-pressed={going} disabled={busy !== null} onClick={goClick}>
              {going && <CheckIcon size={14} />}
              {goLabel}
            </button>
            <button type="button" className={`btn btn-maybe${interested ? ' on' : ''}`} aria-pressed={interested} disabled={busy !== null} onClick={maybeClick}>
              {interested && <StarIcon size={13} />}
              {maybeLabel}
            </button>
            <button
              type="button"
              className={`icon-btn heart${event.liked ? ' on' : ''}`}
              aria-pressed={Boolean(event.liked)}
              aria-label={L.liked.action}
              title={event.liked ? `${L.liked.state}. Press again to take it back.` : `${L.liked.action}: more like this in your feed`}
              onClick={interest}
            >
              <HeartIcon filled={event.liked} />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
