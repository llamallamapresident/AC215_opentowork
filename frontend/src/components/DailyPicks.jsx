// The daily picks pop-up (spec D8, 4.5): once a day, up to three events the assistant
// picked for the user, one at a time, each answered in a tap. Layout mounts
// <DailyPicksGate />, which decides when it appears:
//
// - ?picks=1 opens it, on any page but the questionnaire and the admin area (Chat's
//   "Today's picks", the old /recommendations and /scout addresses).
// - On its own it opens only at a calm moment: on Discover, Catalog or Social, when the
//   picks are in hand within 8 s of the page view, nothing was touched since, no other
//   dialog or event is open and no text is being typed (picks.canAutoOpen). It never
//   opens twice a day in one browser, nor once the server says today's were seen, nor
//   in the visit that finished the quiz: a new account sees the deck first, with the
//   pill, and the pop-up opens by itself from its next visit (picks.firstVisit).
// - The picks' photos load while the picks do (preloadArt), and opening by itself waits
//   a moment for the first one (ART_WAIT_MS), so the pop-up does not open on a bare band.
// - Otherwise a small "✦ Today's picks" pill offers them, docked in the top bar left of
//   Settings (Layout's `pillSlot`), so it never covers a page. Closing the pop-up with
//   picks still open leaves the pill behind, so they stay one tap away until the user
//   answers them or waves the pill away for the day. localStorage 'yardbird.popup' = 'off'
//   silences both (screenshot scripts).
// It checks again on every page view until it has opened once today.
//
// GET /me/picks never calls the model; when today has no set yet, POST makes one (once
// per account and day here, however many times React mounts this). Showing the dialog
// marks the day seen on the server (POST /me/picks/seen). Decisions made anywhere reach
// the picks through the event bus, so a pick decided elsewhere is not offered again.
import { useEffect, useId, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import api from '../api.js'
import { getEmail } from '../auth.js'
import { useAuth } from '../AuthContext.jsx'
import { mergeEventChange, subscribeEventChanges } from '../eventBus.js'
import { DECISION_LABELS, decisionState } from '../format.js'
import EventArt from './EventArt.jsx'
import Modal, { isModalOpen } from './Modal.jsx'
import PromoCard from './PromoCard.jsx'
import { ArrowRightIcon, CheckIcon, ChevronLeftIcon, ChevronRightIcon, CloseIcon, SparkleIcon } from './icons.jsx'
import {
  ART_WAIT_MS,
  INTERACTIONS,
  SETTLE_MS,
  canAutoOpen,
  firstVisit,
  gateBlocked,
  gateMemory,
  isTextField,
  nextOpenIndex,
  nyDay,
  openPicks,
  pagerText,
  popupOff,
  promoChip,
  rememberGate,
  showPill,
} from '../picks.js'
import '../styles/promo.css'

// --- Today's picks, one load per account and day ----------------------------------------------

const days = new Map() // `${account}|${day}` -> { day, promise }
const dayListeners = new Set()
const seenSent = new Set() // the days this tab already told the server about

const slotKey = (user) => `${user}|${nyDay()}`

function notify() {
  for (const listener of dayListeners) listener()
}

function subscribeDays(listener) {
  dayListeners.add(listener)
  return () => dayListeners.delete(listener)
}

function cachedDay(user) {
  return days.get(slotKey(user))?.day ?? null
}

function storeDay(user, day) {
  const key = slotKey(user)
  days.set(key, { ...days.get(key), day })
  preloadArt(day)
  notify()
}

// --- The picks' photos, loaded before the dialog needs them ------------------------------------

const preloaded = new Map() // image url -> a promise that settles when it has loaded or failed

/** Start loading the open picks' photos, the first at high priority, so the pop-up's art
 *  is there when it opens (it used to open on a bare band and the photo popped in 1 to 3 s
 *  later). The browser's cache keeps them for the card's own <img>. */
export function preloadArt(day) {
  if (typeof Image === 'undefined') return
  openPicks(day).forEach((pick, i) => {
    const url = pick.event.image_url
    if (!url || preloaded.has(url)) return
    preloaded.set(
      url,
      new Promise((resolve) => {
        const img = new Image()
        img.decoding = 'async'
        if (i === 0) img.fetchPriority = 'high'
        img.onload = () => resolve()
        img.onerror = () => resolve()
        img.src = url
      }),
    )
  })
}

/** Settles once the first open pick's photo has loaded (or failed), at most `ms` from now;
 *  at once when it has none. */
function firstArtReady(day, ms) {
  const url = openPicks(day)[0]?.event.image_url
  if (!url) return Promise.resolve()
  preloadArt(day)
  return Promise.race([preloaded.get(url), new Promise((resolve) => setTimeout(resolve, ms))])
}

/**
 * Today's picks for `user`. GET first; when it has no set yet and `make` is on, POST
 * makes one. One request at a time per account and day (StrictMode mounts effects twice,
 * and every page view asks), and a set in hand is not fetched again.
 */
export function loadDay(user, { make = true } = {}) {
  const key = slotKey(user)
  const slot = days.get(key) ?? {}
  if (slot.day && (slot.day.status === 'ready' || !make)) return Promise.resolve(slot.day)
  if (slot.promise && (slot.make || !make)) return slot.promise
  const promise = (slot.day ? Promise.resolve(slot.day) : api.getDailyPicks())
    .then((day) => (day.status === 'none' && make ? api.makeDailyPicks() : day))
    .then((day) => {
      storeDay(user, day)
      return day
    })
    .finally(() => {
      const now = days.get(key)
      if (now?.promise === promise) days.set(key, { ...now, promise: null, make: false })
    })
  days.set(key, { ...slot, promise, make })
  return promise
}

/** "Get more picks": a fresh set (POST refresh), which replaces today's. It may hold fewer
 *  than three (only what is left that fits), so nothing on the card promises a number. */
function refreshDay(user) {
  return api.makeDailyPicks({ refresh: true }).then((day) => {
    storeDay(user, day)
    return day
  })
}

// A decision made anywhere changes the picks' events here too.
subscribeEventChanges((change) => {
  if (change.removed) return
  let changed = false
  for (const [key, slot] of days) {
    if (!slot.day?.picks?.some((pick) => pick.event?.id === change.id)) continue
    const picks = slot.day.picks.map((pick) => {
      if (pick.event?.id !== change.id) return pick
      const event = mergeEventChange(pick.event, change)
      return event === pick.event ? pick : { ...pick, event }
    })
    days.set(key, { ...slot, day: { ...slot.day, picks } })
    changed = true
  }
  if (changed) notify()
})

/** Tell the server the day's pop-up was shown, once per tab and day. */
function markSeen(user) {
  const key = slotKey(user)
  if (seenSent.has(key)) return
  seenSent.add(key)
  api.markDailyPicksSeen().catch(() => seenSent.delete(key))
  const day = cachedDay(user)
  if (day && !day.seen) storeDay(user, { ...day, seen: true })
}

// For tests: forget every loaded day.
export function resetDailyPicks() {
  days.clear()
  seenSent.clear()
  preloaded.clear()
  notify()
}

// --- The dialog ---------------------------------------------------------------------------------

/** "1 of 3", then ‹ and "Next ›" around a dot per pick (each dot jumps to its pick),
 *  announced as "Pick 2 of 3". Seen by the user: with only "1 of 3" and faint dots,
 *  nothing said the picks could be browsed without answering them, so the moves are
 *  labelled buttons, disabled at the ends so where you are reads at a glance. */
function Pager({ index, count, onPick }) {
  const first = index === 0
  const last = index === count - 1
  return (
    <div className="promo-pager">
      <span className="promo-pager-text" aria-hidden="true">
        {index + 1} of {count}
      </span>
      <div className="promo-pager-nav">
        <button type="button" className="promo-step" aria-label="Previous pick" title="Previous pick" disabled={first} onClick={() => onPick(index - 1, 'Previous pick')}>
          <ChevronLeftIcon size={16} />
        </button>
        <span className="promo-dots">
          {Array.from({ length: count }, (_, i) => (
            <button
              key={i}
              type="button"
              className={`promo-dot${i === index ? ' on' : ''}`}
              aria-label={pagerText(i, count)}
              aria-current={i === index ? 'true' : undefined}
              onClick={() => onPick(i)}
            />
          ))}
        </span>
        <button type="button" className="promo-step promo-step-next" aria-label="Next pick" title="Next pick" disabled={last} onClick={() => onPick(index + 1, 'Next pick')}>
          <span aria-hidden="true">Next</span>
          <ChevronRightIcon size={16} />
        </button>
      </div>
      <span className="sr-only" aria-live="polite">
        {pagerText(index, count)}
      </span>
    </div>
  )
}

/** What the dialog shows once nothing is left to answer (or there never was anything). */
/** What the user answered this time, in a few words: "1 going · 1 interested · 1 hidden". */
export function answeredSummary(picks) {
  const counts = new Map()
  for (const pick of picks ?? []) {
    const state = decisionState(pick.event)
    if (state) counts.set(state, (counts.get(state) ?? 0) + 1)
  }
  const words = { going: 'going', interested: 'maybe', liked: 'interested', dismissed: 'hidden' }
  return Object.keys(words)
    .filter((state) => counts.has(state))
    .map((state) => `${counts.get(state)} ${words[state]}`)
    .join(' · ')
}

/** The done card's words. `empty`: no set could be made today; `exhausted`: asking for
 *  more found nothing else that fits; `caughtUp`: today's set was answered on an earlier
 *  opening (the server leaves decided picks out). Otherwise the user just answered them,
 *  and "Nice." only when one of the answers was a yes: after turning every pick down it
 *  read as cheering a miss (`allHidden`). What comes next is worded for whether another
 *  set can still be asked for today, with no number: a set may hold fewer than three. */
export function doneWords({ empty, exhausted, caughtUp = false, allHidden = false, refreshesLeft }) {
  if (exhausted) {
    return { title: "That's everything for now", text: 'Nothing else in the next week fits you right now. Ask in Chat for something specific.' }
  }
  if (empty) return { title: 'No picks for today yet', text: 'Nothing new in the next week fits yet. Ask in Chat for something specific.' }
  const next =
    refreshesLeft > 0
      ? 'Want a few more now? Or ask Chat for something specific.'
      : 'Come back tomorrow for new picks, or ask Chat for something specific.'
  if (caughtUp) return { title: "You're all caught up", text: `You've answered today's picks. ${next}` }
  if (allHidden) return { title: "You've handled today's picks", text: `None of these were for you. ${next}` }
  return { title: "You've handled today's picks", text: `Nice. ${next}` }
}

/** What the user answered, pick by pick: a small square of its art, its title and the
 *  answer, so the done card is a receipt of the moment rather than an empty band, and
 *  "Your plans" is one tap away when something went into them. */
function Recap({ picks, onPlans }) {
  const answered = picks.filter((pick) => decisionState(pick.event))
  if (answered.length === 0) return null
  const planned = answered.some((pick) => ['going', 'interested', 'liked'].includes(decisionState(pick.event)))
  return (
    <div className="promo-recap">
      <ul aria-label="Your answers">
        {answered.map(({ event }) => {
          const state = decisionState(event)
          return (
            <li key={event.id} className="promo-recap-row">
              <EventArt event={event} fit="cover" className="promo-recap-art" />
              <span className="promo-recap-title">{event.title}</span>
              <span className={`state-pill state-pill-${state}`}>
                {state === 'going' && <CheckIcon size={11} />}
                {DECISION_LABELS[state].state}
              </span>
            </li>
          )
        })}
      </ul>
      {planned && (
        <button type="button" className="promo-recap-plans" onClick={onPlans}>
          See your plans
          <ArrowRightIcon size={13} />
        </button>
      )}
    </div>
  )
}

function DoneCard({ titleId, titleRef, empty, exhausted, caughtUp, summary, picks = [], refreshesLeft, refreshing, refreshError, onRefresh, onChat, onPlans }) {
  const allHidden = picks.length > 0 && picks.every((pick) => decisionState(pick.event) === 'dismissed')
  const words = doneWords({ empty, exhausted, caughtUp, allHidden, refreshesLeft })
  const more = !empty && !exhausted && refreshesLeft > 0
  return (
    <div className="promo-card promo-done">
      <div className="promo-art promo-done-art" aria-hidden="true">
        <span className="promo-done-mark">{empty || exhausted ? <SparkleIcon size={26} /> : <CheckIcon size={28} />}</span>
      </div>
      <div className="promo-done-main">
        <div className="promo-body promo-done-body">
          <h2 id={titleId} ref={titleRef} tabIndex={-1} className="promo-title">
            {words.title}
          </h2>
          {summary && <p className="promo-done-summary">{summary}</p>}
          <Recap picks={picks} onPlans={onPlans} />
          <p className="promo-done-text">{words.text}</p>
          {refreshError && (
            <p className="promo-error" role="alert">
              {refreshError}
            </p>
          )}
        </div>
        <div className="promo-actions promo-done-actions">
          {more && (
            <button type="button" className="btn btn-primary" disabled={refreshing} onClick={onRefresh}>
              <SparkleIcon size={13} />
              {refreshing ? 'Picking…' : 'Get more picks'}
            </button>
          )}
          <button type="button" className={`btn${more ? '' : ' btn-primary'}`} onClick={onChat}>
            Ask in Chat
          </button>
        </div>
      </div>
    </div>
  )
}

/** The dialog's loading state: the card's shape, shimmering. */
function LoadingCard({ titleId }) {
  return (
    <div className="promo-card promo-loading" aria-busy="true">
      <div className="promo-art promo-skel-art" />
      <div className="promo-body">
        <h2 id={titleId} className="sr-only">
          Loading today's picks
        </h2>
        <div className="promo-skel-line promo-skel-short" />
        <div className="promo-skel-line promo-skel-title" />
        <div className="promo-skel-line" />
        <div className="promo-skel-line promo-skel-short" />
      </div>
    </div>
  )
}

function PicksDialog({ open, user, day, failed, onRetry, onClose }) {
  const navigate = useNavigate()
  const titleId = useId()
  const titleRef = useRef(null)
  const [ids, setIds] = useState(null) // the picks this opening shows, fixed while it is open
  const [index, setIndex] = useState(0)
  const [done, setDone] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [refreshError, setRefreshError] = useState(null)
  const [refreshed, setRefreshed] = useState(false) // this opening asked for more picks
  const touch = useRef(null)
  const pagerFocus = useRef(null) // the pager button (its label) the last move came from

  // Each opening takes the picks still open at that moment, and keeps them (with their
  // answers showing) until it closes; a fresh set ("Get more picks") starts over.
  const generation = day ? `${day.for_day}|${day.generated_at ?? ''}|${(day.picks ?? []).map((pick) => pick.event?.id).join(',')}` : null
  useEffect(() => {
    if (!open) {
      setIds(null)
      setRefreshed(false)
      return
    }
    if (!day) return
    setIds(openPicks(day).map((pick) => pick.event.id))
    setIndex(0)
    setDone(false)
    setRefreshError(null)
    // A new set, or the first set after loading; not every bus update.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, generation])

  const picks = (ids ?? []).map((id) => day?.picks.find((pick) => pick.event.id === id)).filter(Boolean)
  const current = picks[Math.min(index, picks.length - 1)]
  const showDone = ids !== null && (done || picks.length === 0)

  // The title of what is showing is where reading starts, on opening and on every move.
  useEffect(() => {
    if (!open) return
    const dialog = titleRef.current?.closest('[role="dialog"]')
    // Paging with ‹ or Next keeps focus on that button (the card, pager included, is
    // rebuilt for each pick), so Next can be pressed again; the live region says which
    // pick is showing. A button that just became disabled (Next on the last pick) hands
    // focus to the title.
    const stepped = pagerFocus.current
    pagerFocus.current = null
    const again = stepped && dialog?.querySelector(`.promo-pager button[aria-label="${stepped}"]`)
    if (again && !again.disabled) {
      again.focus({ preventScroll: true })
      return
    }
    const active = document.activeElement
    if (titleRef.current && (!active || active === document.body || active === dialog || dialog?.contains(active))) {
      titleRef.current.focus({ preventScroll: true })
    }
  }, [open, current?.event.id, showDone])

  // Moving by hand (the pager, ← →, a swipe) stops at the first and the last pick, like
  // the pager's disabled ends; answering a pick still moves on to the next open one.
  const go = (i, from = null) => {
    if (picks.length === 0) return
    pagerFocus.current = from
    setDone(false)
    setIndex(Math.max(0, Math.min(picks.length - 1, i)))
  }
  // Read at the time it runs (a pick moves on a moment after its answer is saved), so it
  // sees that answer: the picks as they are now, not as the click found them.
  const latest = useRef({ picks, index })
  latest.current = { picks, index }
  const advance = () => {
    const { picks: now, index: at } = latest.current
    const next = nextOpenIndex(now, at)
    if (next === -1) setDone(true)
    else setIndex(next)
  }

  async function refresh() {
    setRefreshing(true)
    setRefreshError(null)
    try {
      await refreshDay(user)
      setRefreshed(true)
    } catch (err) {
      setRefreshError(err?.status === 429 ? "That's all the fresh picks for today. Come back tomorrow." : "Couldn't get more picks. Try again.")
    } finally {
      setRefreshing(false)
    }
  }

  const toChat = () => {
    onClose()
    navigate('/chat')
  }
  const toPlans = () => {
    onClose()
    navigate('/saved')
  }
  const toCatalog = (id) => {
    onClose()
    navigate(`/catalog?event=${id}`)
  }

  // ← and → move between picks; the keys stop here, so nothing behind the dialog (the
  // deck's own arrows) sees them.
  function onKeyDown(e) {
    if (showDone || picks.length < 2 || e.altKey || e.ctrlKey || e.metaKey || isTextField(e.target)) return
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
    e.preventDefault()
    e.stopPropagation()
    go(index + (e.key === 'ArrowRight' ? 1 : -1))
  }
  // A sideways swipe does the same on a touch screen.
  const onPointerDown = (e) => {
    touch.current = e.pointerType === 'mouse' || e.target.closest('a, button, .promo-details') ? null : { x: e.clientX, y: e.clientY }
  }
  const onPointerUp = (e) => {
    const start = touch.current
    touch.current = null
    if (!start || showDone || picks.length < 2) return
    const dx = e.clientX - start.x
    const dy = e.clientY - start.y
    if (Math.abs(dx) <= 50 || Math.abs(dx) <= 1.5 * Math.abs(dy)) return
    // Once the touch has ended: moving now would remove the card the touch began on
    // before its touchend, and the browser then swallowed the next tap's click.
    const to = index + (dx < 0 ? 1 : -1)
    setTimeout(() => go(to), 0)
  }

  let body
  if (failed && !day) {
    body = (
      <div className="promo-card promo-done">
        <div className="promo-art promo-done-art" aria-hidden="true" />
        <div className="promo-done-main">
          <div className="promo-body promo-done-body">
            <h2 id={titleId} ref={titleRef} tabIndex={-1} className="promo-title">
              Couldn't load today's picks
            </h2>
            <p className="promo-done-text">Check your connection, then try again.</p>
          </div>
          <div className="promo-actions promo-done-actions">
            <button type="button" className="btn btn-primary" onClick={onRetry}>
              Try again
            </button>
          </div>
        </div>
      </div>
    )
  } else if (ids === null) {
    body = <LoadingCard titleId={titleId} />
  } else if (showDone) {
    body = (
      <DoneCard
        titleId={titleId}
        titleRef={titleRef}
        empty={picks.length === 0 && !refreshed && !day?.generated_at && (day?.picks ?? []).length === 0}
        caughtUp={picks.length === 0 && !refreshed && Boolean(day?.generated_at || (day?.picks ?? []).length)}
        exhausted={refreshed && picks.length === 0}
        summary={answeredSummary(picks)}
        picks={picks}
        onPlans={toPlans}
        refreshesLeft={day?.refreshes_left ?? 0}
        refreshing={refreshing}
        refreshError={refreshError}
        onRefresh={refresh}
        onChat={toChat}
      />
    )
  } else {
    body = (
      <PromoCard
        key={current.event.id}
        pick={current}
        chip={promoChip(day)}
        titleId={titleId}
        titleRef={titleRef}
        onAdvance={advance}
        onOpenInCatalog={toCatalog}
        foot={
          <p className="promo-foot">
            <Link to="/chat" onClick={onClose}>
              Ask for more in Chat
              <ArrowRightIcon size={14} />
            </Link>
          </p>
        }
        pager={picks.length > 1 ? <Pager index={index} count={picks.length} onPick={go} /> : null}
      />
    )
  }

  return (
    <Modal open={open} onClose={onClose} variant="fullscreen-mobile" labelledBy={titleId} initialFocusRef={titleRef} className="promo-modal">
      <div className="promo" onKeyDown={onKeyDown} onPointerDown={onPointerDown} onPointerUp={onPointerUp}>
        <button type="button" className="promo-close" aria-label="Close today's picks" title="Close" onClick={onClose}>
          <CloseIcon size={16} />
        </button>
        {body}
      </div>
    </Modal>
  )
}

// --- The gate -----------------------------------------------------------------------------------

/** The pill that offers today's picks when the pop-up did not open by itself, or was
 *  closed with picks left. `docked`: in the top bar, left of Settings, so it never covers
 *  what the page is for (the deck's card, Catalog's Map/List pill); its words shrink to
 *  "Picks" on phones and to the mark and count at tablet widths (styles/promo.css).
 *  Without a top bar to dock in, it floats under where one would be. */
function PicksPill({ left, onOpen, onDismiss, docked = false }) {
  return (
    <div className={`promo-pill-wrap${docked ? ' promo-pill-docked' : ''}`}>
      <div className="promo-pill">
        <button type="button" className="promo-pill-open" onClick={onOpen} aria-label={`Today's picks: ${left} waiting`} title="Today's picks">
          <SparkleIcon size={13} />
          <span className="promo-pill-long">Today's picks</span>
          <span className="promo-pill-short">Picks</span>
          <span className="promo-pill-count">{left}</span>
        </button>
        <button type="button" className="promo-pill-x" aria-label="Not now: hide today's picks" title="Not now" onClick={onDismiss}>
          <CloseIcon size={12} />
        </button>
      </div>
    </div>
  )
}

/** `pillSlot`: the top bar's element the pill docks in (Layout); null until it exists.
 *  Left out (tests, pages without the shell), the pill floats. */
export function DailyPicksGate({ pillSlot }) {
  const { session } = useAuth()
  const user = session?.email ?? getEmail() ?? ''
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const { pathname } = location
  const blocked = gateBlocked(pathname)
  const asked = params.get('picks') === '1'
  const day = useSyncExternalStore(subscribeDays, () => (user ? cachedDay(user) : null))
  const [autoOpened, setAutoOpened] = useState(false)
  const [pill, setPill] = useState(false)
  const [failed, setFailed] = useState(false)
  const open = Boolean(user) && !blocked && (asked || autoOpened)
  const left = openPicks(day).length
  // The address as the router has it now (?event= may arrive after the page view).
  const search = useRef(location.search)
  search.current = location.search

  // Every page view: would now be a calm moment to open by itself? Otherwise the pill.
  useEffect(() => {
    setAutoOpened(false)
    if (blocked || !user) return undefined
    const today = nyDay()
    const memory = gateMemory(user, today)
    if (memory.dismissed || popupOff()) {
      setPill(false)
      return undefined
    }
    const viewStart = performance.now()
    let interacted = false
    let live = true
    let timer = null
    const touched = () => {
      interacted = true
    }
    for (const type of INTERACTIONS) window.addEventListener(type, touched, { capture: true, passive: true })

    // Once it has opened today, only the pill is left to decide: no new set is made for it.
    loadDay(user, { make: !memory.opened })
      .then(() => {
        if (!live) return
        const arrivedAfter = performance.now() - viewStart
        const decide = () => {
          if (!live) return
          const now = cachedDay(user)
          const waiting = openPicks(now).length
          const memoryNow = gateMemory(user, today)
          const off = popupOff()
          if (waiting === 0) setPill(false)
          else if (
            canAutoOpen({
              pathname,
              search: search.current,
              firstVisit: firstVisit(user, today),
              arrivedAfter,
              interacted,
              dialogOpen: isModalOpen(),
              focusInField: isTextField(document.activeElement),
              seen: now?.seen,
              memory: memoryNow,
              off,
            })
          ) {
            setAutoOpened(true)
          } else setPill(showPill({ left: waiting, memory: memoryNow, off }))
        }
        // The page shows first (SETTLE_MS), and the first pick's photo gets a moment to
        // arrive, so the pop-up opens on its art rather than on a bare band.
        const ready = () => {
          if (live) firstArtReady(cachedDay(user), ART_WAIT_MS).then(decide)
        }
        if (arrivedAfter >= SETTLE_MS) ready()
        else timer = setTimeout(ready, SETTLE_MS - arrivedAfter)
      })
      .catch(() => {
        // No picks to offer this time; the next page view tries again.
      })

    return () => {
      live = false
      clearTimeout(timer)
      for (const type of INTERACTIONS) window.removeEventListener(type, touched, { capture: true })
    }
  }, [pathname, user, blocked])

  // ?picks=1: load (and make) today's picks for the dialog.
  useEffect(() => {
    if (!asked || blocked || !user) return
    setFailed(false)
    loadDay(user).catch(() => setFailed(true))
  }, [asked, blocked, user])

  // The dialog's first appearance today: never again by itself today, and seen on the server.
  useEffect(() => {
    if (!open) return
    rememberGate(user, nyDay(), { opened: true })
    setPill(false)
    markSeen(user)
  }, [open, user])

  function close() {
    setAutoOpened(false)
    // The pop-up shrinks into the pill while picks are left (shown only if some are).
    setPill(showPill({ left: 1, memory: gateMemory(user, nyDay()), off: popupOff() }))
    if (asked) {
      setParams(
        (next) => {
          next.delete('picks')
          return next
        },
        { replace: true },
      )
    }
  }

  function openFromPill() {
    setParams((next) => {
      next.set('picks', '1')
      return next
    })
  }

  function dismissPill() {
    rememberGate(user, nyDay(), { dismissed: true })
    setPill(false)
  }

  function retry() {
    setFailed(false)
    loadDay(user).catch(() => setFailed(true))
  }

  if (blocked || !user) return null
  return (
    <>
      {/* Not on Chat, whose header has its own "Today's picks" button. */}
      {pill && !open && left > 0 && pathname !== '/chat' &&
        (pillSlot === undefined ? (
          <PicksPill left={left} onOpen={openFromPill} onDismiss={dismissPill} />
        ) : (
          pillSlot && createPortal(<PicksPill docked left={left} onOpen={openFromPill} onDismiss={dismissPill} />, pillSlot)
        ))}
      <PicksDialog open={open} user={user} day={day} failed={failed} onRetry={retry} onClose={close} />
    </>
  )
}
