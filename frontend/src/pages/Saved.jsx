// Saved (/saved): the user's own plans, the fifth destination. Like YouTube's "You" and
// TikTok's favorites, the things the user kept have a home of their own at the end of the
// nav, apart from Social (where their friends are going).
//
// The upcoming events they said I'll go, Maybe or ♥ Interested to (GET /me/plans), by
// day, with a filter (All · Going · Maybe · Interested, each with its count, in ?show=)
// and, over All and Going, a "Next up" card for the soonest event they are going to. Each
// row has the event's art, its time (or how long it has been on), its place, the friends
// going, and the user's state as a pill that opens a menu: switch to I'll go, Maybe or
// the heart alone, or Remove from Saved (with Undo, in the row). A row stays where it is
// while the user is on the page and settles when the filter changes or the page is next
// shown (saved.js). A tap on a row opens the event panel over the page (?event=). Rows
// report implicit signals as the `list` surface, like Social's.
//
// The list is remembered for the session, so coming back shows it at once while the
// fresh one loads, and it follows every decision published on the event bus: an RSVP
// made in the panel, the deck, Chat or the daily picks shows here at once (eventBus.js).
// The logic that does not need React is in saved.js; the day groups and each row's line
// are Social's (social.js).
//
// The header also leads to the recap (/recap), the look back at what the user went to:
// in the first week of a month, until it is opened, it says last month's is ready.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '../api.js'
import { getToken } from '../auth.js'
import { subscribeEventChanges } from '../eventBus.js'
import { DECISION_LABELS, decisionState, eventPlace, timeUntil, whenShort } from '../format.js'
import {
  SAVED_FILTERS,
  applySavedChange,
  changeSaved,
  countSaved,
  filterSaved,
  isSaved,
  liveCue,
  nextUp,
  refreshSaved,
  removeSaved,
  restoreSaved,
  savedError,
  savedFilter,
  settleSaved,
} from '../saved.js'
import { readSeen, recapIsNew } from '../recap.js'
import { useCardSignals } from '../signals.js'
import { planDays, planLine, planWhen } from '../social.js'
import Dropdown from '../components/Dropdown.jsx'
import EventPanel, { decisionError, useOpenEvent } from '../components/EventPanel.jsx'
import FriendsGoing from '../components/FriendsGoing.jsx'
import Segmented from '../components/Segmented.jsx'
import Thumbnail from '../components/Thumbnail.jsx'
import {
  BookmarkIcon, ChatIcon, CheckIcon, ChevronIcon, ChevronRightIcon, CloseIcon, CompassIcon, GridIcon, HeartIcon, SparkleIcon,
  StarIcon, UndoIcon,
} from '../components/icons.jsx'
import '../styles/social.css' // the day headings, empty states and shimmer Saved shares with Social
import '../styles/saved.css'

/** The way to the recap: "Your November recap is ready" with a New mark in the first week
 *  of a month until it is opened, where it plays the story on arrival; "Your recap" after. */
function RecapLink() {
  const now = new Date()
  const fresh = recapIsNew(now, readSeen())
  const month = new Date(now.getFullYear(), now.getMonth() - 1, 1).toLocaleString('en-US', { month: 'long' })
  return (
    <Link to={fresh ? '/recap?play=1' : '/recap'} className={`saved-recap${fresh ? ' saved-recap-new' : ''}`} viewTransition>
      <SparkleIcon size={14} />
      {fresh ? `Your ${month} recap is ready` : 'Your recap'}
      {fresh && <span className="saved-recap-badge">New</span>}
    </Link>
  )
}

// --- What the page remembers between visits --------------------------------------------

// Per signed-in user (by token), in memory only: a reload starts from the backend.
// { saved, error }: saved (saved.js) is null until loaded; error is the failed load's.
const remembered = new Map()
let mounted = 0

const EMPTY = { saved: null, error: null }

// Decisions published while the page is not on screen, applied to what it remembers, so
// the next visit shows them at once (the page applies them itself while it is mounted).
subscribeEventChanges((change) => {
  if (mounted > 0) return
  const key = getToken()
  const kept = remembered.get(key)
  if (!kept?.saved) return
  const saved = applySavedChange(kept.saved, change)
  if (saved !== kept.saved) remembered.set(key, { ...kept, saved })
})

/** The saved list, loaded, remembered, and kept in step with the bus. */
function useSavedData() {
  const key = getToken()
  const [data, setData] = useState(() => {
    const kept = remembered.get(key)
    // Rows taken out since they were shown go now, not after the reload.
    return kept ? { ...kept, saved: kept.saved && settleSaved(kept.saved) } : EMPTY
  })

  const update = useCallback(
    (fn) =>
      setData((current) => {
        const next = fn(current)
        if (next !== current) remembered.set(key, next)
        return next
      }),
    [key],
  )

  const load = useCallback(async () => {
    try {
      const { events } = await api.getMyPlans()
      update((current) => ({ ...current, saved: refreshSaved(current.saved, events ?? []), error: null }))
    } catch (err) {
      update((current) => ({ ...current, error: err }))
    }
  }, [update])

  /** Try again after a failed first load: the skeleton while it runs. */
  const retry = useCallback(() => {
    update((current) => ({ ...current, error: null }))
    load()
  }, [load, update])

  useEffect(() => {
    mounted += 1
    load()
    // On screen, the page applies published decisions itself.
    const stop = subscribeEventChanges((change) =>
      update((current) => {
        if (!current.saved) return current
        const saved = applySavedChange(current.saved, change)
        return saved === current.saved ? current : { ...current, saved }
      }),
    )
    return () => {
      mounted -= 1
      stop()
    }
  }, [load, update])

  /** The panel changed an event: swap it in (it is published on the bus too). */
  const replaceEvent = useCallback(
    (id, next) =>
      update((current) =>
        current.saved && next
          ? { ...current, saved: { ...current.saved, events: current.saved.events.map((e) => (e.id === id ? next : e)) } }
          : current,
      ),
    [update],
  )

  /** Rows taken out go, and every row counts as what it is now (a filter change). */
  const settle = useCallback(
    () => update((current) => (current.saved ? { ...current, saved: settleSaved(current.saved) } : current)),
    [update],
  )

  return { ...data, retry, replaceEvent, settle }
}

// --- Small pieces ----------------------------------------------------------------------

/** A friendly box for an empty list or a failure (Social's look): a mark, a line, a next step. */
function EmptyState({ icon, title, children, actions }) {
  return (
    <div className="social-empty saved-empty fade-in">
      <div className="social-empty-mark" aria-hidden="true">
        {icon}
      </div>
      <p className="social-empty-title">{title}</p>
      {children && <p className="social-empty-text">{children}</p>}
      {actions && <div className="social-empty-actions">{actions}</div>}
    </div>
  )
}

/** Placeholder rows the size of real ones, so the list does not jump when it arrives. */
function SavedSkeleton() {
  return (
    <div className="saved-skeleton" aria-hidden="true">
      <div className="social-skel saved-skel-seg" />
      <div className="social-skel social-skel-day" />
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="saved-skel-row">
          <div className="social-skel saved-skel-thumb" />
          <div className="social-skel-lines">
            <div className="social-skel social-skel-line" />
            <div className="social-skel social-skel-line social-skel-short" />
          </div>
        </div>
      ))}
    </div>
  )
}

const KIND_ICONS = {
  going: <CheckIcon size={11} />,
  interested: <StarIcon size={11} />,
  liked: <HeartIcon size={11} filled />,
}

/** The menu's choices: the three ways to keep an event, in the order the panel offers them. */
const CHOICES = [
  { kind: 'going', state: 'going', icon: <CheckIcon size={15} /> },
  { kind: 'maybe', state: 'interested', icon: <StarIcon size={15} /> },
  { kind: 'interested', state: 'liked', icon: <HeartIcon size={15} filled /> },
]

/** Opens the menu upward when there is no room for it below its pill: above the phone's
 *  tab bar, or the bottom of the window. A data attribute, which React leaves alone while
 *  the menu animates out. Runs once the menu is in the page, before it is painted. */
function placeMenu(heading) {
  const menu = heading?.closest('.dropdown-menu')
  const button = menu?.parentElement?.querySelector('.dropdown-button')
  if (!menu || !button) return
  const floor = Math.min(window.innerHeight, document.querySelector('.tabbar')?.getBoundingClientRect().top ?? Infinity) - 8
  const below = menu.getBoundingClientRect().height + 6
  const pill = button.getBoundingClientRect()
  if (pill.bottom + below > floor && pill.top - below > (document.querySelector('.topbar')?.getBoundingClientRect().bottom ?? 0)) {
    menu.dataset.up = ''
  }
}

/** The user's state as a pill that opens a small menu: another kind of saved, or Remove. */
function StateMenu({ event, busy, onChange, onRemove }) {
  const state = decisionState(event) // going, interested (Maybe) or liked: the row is saved
  const label = DECISION_LABELS[state]
  return (
    <Dropdown
      label={
        <>
          {KIND_ICONS[state]}
          {label.state}
          <ChevronIcon size={12} />
        </>
      }
      ariaLabel={`${label.state}: change or remove`}
      buttonClassName={`state-pill state-pill-${state} saved-state`}
      align="right"
      menuClassName="saved-menu"
    >
      {(close) => (
        <>
          <p className="menu-heading" ref={placeMenu}>
            Your plan
          </p>
          {CHOICES.map((choice) => {
            const current = choice.state === state
            const words = DECISION_LABELS[choice.state].action
            return (
              <button
                key={choice.kind}
                type="button"
                className={`menu-item saved-menu-${choice.kind}`}
                aria-pressed={current}
                disabled={busy}
                onClick={() => {
                  close()
                  if (!current) onChange(choice.kind)
                }}
              >
                {choice.icon}
                <span className="saved-menu-words">
                  {choice.kind === 'going' && event.rsvp_url && !current ? `${words} · RSVP ↗` : words}
                </span>
                {current && <span className="saved-menu-now">Current</span>}
              </button>
            )
          })}
          <div className="saved-menu-sep" role="separator" />
          <button
            type="button"
            className="menu-item saved-menu-remove"
            disabled={busy}
            onClick={() => {
              close()
              onRemove()
            }}
          >
            <CloseIcon size={15} />
            Remove from Saved
          </button>
        </>
      )}
    </Dropdown>
  )
}

/** One saved event: its art, title, time (or how long it has been on) and place, the
 *  friends going, and the user's state, to change or remove (or Undo, once removed). */
function SavedRow({ event, base, position, href, now, onAnnounce }) {
  const ref = useRef(null)
  // Implicit signals: the user's plans report as the `list` surface, as Social's rows do.
  useCardSignals(ref, { eventId: event.id, surface: 'list', position })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const saved = isSaved(event)
  const live = liveCue(event, now)
  const place = eventPlace(event)?.name

  // Every change publishes on the bus (decisions.js), which is how the list hears it.
  async function run(call, said) {
    setBusy(true)
    setError(null)
    try {
      await call()
      onAnnounce(said)
    } catch (err) {
      setError(decisionError(err))
    } finally {
      setBusy(false)
    }
  }

  const change = (kind) =>
    run(() => changeSaved(event, kind), `${event.title}: ${DECISION_LABELS[SAVED_FILTERS.find((f) => f.value === kind).state].state}.`)
  const remove = () => run(() => removeSaved(event), `Removed ${event.title} from Saved.`)
  const undo = () => run(() => restoreSaved(event, base), `${event.title} is back in Saved.`)

  return (
    <li ref={ref} className={`saved-row${saved ? '' : ' saved-row-off'}`}>
      <div className="saved-row-art">
        <Thumbnail event={event} size={60} />
      </div>
      <div className="saved-row-main">
        {/* The title's link covers the whole row (::after), so anywhere opens the panel. */}
        <Link to={href} className="saved-row-link" preventScrollReset>
          {event.title}
        </Link>
        <p className="saved-row-line">
          {live ? (
            <>
              <span className="live">{live}</span>
              {place && <span> · {place}</span>}
            </>
          ) : (
            planLine(event, now)
          )}
        </p>
        <FriendsGoing event={event} compact />
        {error && (
          <p className="saved-row-error" role="alert">
            {error}
          </p>
        )}
      </div>
      <div className="saved-row-side">
        {saved ? (
          <StateMenu event={event} busy={busy} onChange={change} onRemove={remove} />
        ) : (
          <span className="saved-row-undo">
            <span className="state-pill state-pill-dismissed">{event.dismissed ? DECISION_LABELS.dismissed.state : 'Removed'}</span>
            <button type="button" className="btn btn-small btn-ghost saved-undo" onClick={undo} disabled={busy}>
              <UndoIcon size={13} />
              Undo
            </button>
          </span>
        )}
      </div>
    </li>
  )
}

/** The soonest event the user is going to, over the list: when, where, who else. */
function NextUp({ event, href, now }) {
  const live = liveCue(event, now)
  const soon = timeUntil(event, now)
  // "Tomorrow" is already the start of its date line.
  const cue = live ?? (soon === 'Tomorrow' ? null : soon)
  const place = eventPlace(event)?.name
  // Under way, the cue says when; else the day and time ("Tomorrow · 6 PM").
  const line = live ? (place ?? planWhen(event, now)) : [whenShort(event, now), place].filter(Boolean).join(' · ')
  return (
    <section className="saved-next fade-in" aria-labelledby="saved-next-head">
      <Thumbnail event={event} size={64} />
      <div className="saved-next-main">
        <p className="saved-next-eyebrow" id="saved-next-head">
          <span>Next up</span>
          {cue && <span className={live ? 'live' : 'saved-next-soon'}>{cue}</span>}
        </p>
        {/* The title's link covers the card (::after), like a row's. */}
        <Link to={href} className="saved-next-link" preventScrollReset>
          {event.title}
        </Link>
        <p className="saved-next-line">{line}</p>
        <FriendsGoing event={event} compact />
      </div>
      <ChevronRightIcon size={18} />
    </section>
  )
}

// What each filter's empty list says, and the way on.
const EMPTY_WORDS = {
  all: {
    title: 'Nothing saved yet',
    text: "Tap ♥ or I'll go on an event in Discover, Catalog or Chat and it lands here, by day.",
  },
  going: {
    title: "You're not going to anything yet",
    text: "Say I'll go to an event and it shows up here, with the next one at the top.",
  },
  maybe: {
    title: 'Nothing on Maybe',
    text: "Maybe keeps an event here without committing. Find it in an event's details.",
  },
  interested: {
    title: 'No hearted events',
    text: 'Tap ♥ on an event in Discover, Catalog or Chat to keep it here and see more like it.',
  },
}

function Ways() {
  return (
    <>
      <Link to="/" className="btn btn-primary" viewTransition>
        <CompassIcon size={16} />
        Discover
      </Link>
      <Link to="/catalog" className="btn" viewTransition>
        <GridIcon size={16} />
        Catalog
      </Link>
      <Link to="/chat" className="btn" viewTransition>
        <ChatIcon size={16} />
        Chat
      </Link>
    </>
  )
}

// --- The page --------------------------------------------------------------------------

export default function Saved() {
  const [params, setParams] = useSearchParams()
  const data = useSavedData()
  const { saved, error } = data
  const show = savedFilter(params.get('show'))
  const panel = useOpenEvent(saved?.events)
  const [announcement, setAnnouncement] = useState('')
  const now = useMemo(() => new Date(), [saved]) // eslint-disable-line react-hooks/exhaustive-deps

  const counts = saved ? countSaved(saved) : null
  const shown = saved ? filterSaved(saved, show) : null
  const days = shown ? planDays(shown, now) : []
  const next = saved && (show === 'all' || show === 'going') ? nextUp(saved.events, now) : null
  // A brand-new account: the filter would only count four zeros over the empty state.
  const filterShown = saved && saved.events.length > 0
  let position = 0

  function setShow(value) {
    data.settle()
    setParams(
      (p) => {
        if (value === 'all') p.delete('show')
        else p.set('show', value)
        return p
      },
      { replace: true, preventScrollReset: true },
    )
  }

  const eventHref = (id) => {
    const query = new URLSearchParams(params)
    query.set('event', String(id))
    return `?${query}`
  }

  const options = SAVED_FILTERS.map(({ value, label }) => ({
    value,
    label: (
      <>
        {label}{' '}
        <span className="saved-seg-count">{counts?.[value] ?? 0}</span>
      </>
    ),
  }))

  const empty = shown && shown.length === 0 ? (counts.all === 0 ? EMPTY_WORDS.all : EMPTY_WORDS[show]) : null

  return (
    <div className="saved">
      <div className="page-head saved-head">
        {/* Named, and its text fixed for the page, so changing pages slides titles cleanly. */}
        <div style={{ viewTransitionName: 'page-title-saved', viewTransitionClass: 'page-title' }}>
          <h1>Saved</h1>
          <p className="subtitle">Your plans, and the events you ♥.</p>
        </div>
        <RecapLink />
      </div>

      {next && <NextUp event={next} href={eventHref(next.id)} now={now} />}

      {filterShown && (
        <Segmented className="saved-filter" ariaLabel="Show" value={show} onChange={setShow} options={options} />
      )}

      {error && !saved && (
        <EmptyState
          icon={<BookmarkIcon size={22} />}
          title="We couldn't load your saved events."
          actions={
            <button type="button" className="btn" onClick={data.retry}>
              Try again
            </button>
          }
        >
          {savedError(error)}
        </EmptyState>
      )}
      {!saved && !error && (
        <>
          <p className="sr-only" role="status">
            Loading your saved events…
          </p>
          <SavedSkeleton />
        </>
      )}
      {error && saved && (
        <p className="social-notice" role="status">
          Your saved events didn't refresh.{' '}
          <button type="button" className="social-link-button" onClick={data.retry}>
            Try again
          </button>
        </p>
      )}

      {empty && (
        <EmptyState
          icon={<BookmarkIcon size={22} />}
          title={empty.title}
          actions={
            counts.all === 0 ? (
              <Ways />
            ) : (
              <button type="button" className="btn" onClick={() => setShow('all')}>
                Show all saved
              </button>
            )
          }
        >
          {empty.text}
        </EmptyState>
      )}

      {days.map((group) => (
        <section key={group.key} className="social-day saved-day" aria-labelledby={`saved-day-${group.key}`}>
          <h2 className="social-day-head" id={`saved-day-${group.key}`}>
            {group.title}
            {group.subtitle && <span className="social-day-sub">{group.subtitle}</span>}
          </h2>
          <ul className="saved-rows">
            {group.events.map((event) => {
              const row = (
                <SavedRow
                  key={event.id}
                  event={event}
                  base={saved.base.get(event.id)}
                  position={position}
                  href={eventHref(event.id)}
                  now={now}
                  onAnnounce={setAnnouncement}
                />
              )
              position += 1
              return row
            })}
          </ul>
        </section>
      ))}

      <p className="sr-only" role="status">
        {announcement}
      </p>

      {/* Waits for the list, so a shared ?event= link does not say "not in the list" while it loads. */}
      <EventPanel
        variant="overlay"
        open={panel.isOpen && saved !== null}
        event={panel.event}
        onChange={(changed) => panel.event && data.replaceEvent(panel.event.id, changed)}
        onClose={panel.close}
      />
    </div>
  )
}
