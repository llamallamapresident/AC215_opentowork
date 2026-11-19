// Social (/social): where the user's friends are going, and the friends themselves. The
// user's own plans are on Saved (/saved, pages/Saved.jsx).
//
// Friends' plans (the default): the upcoming events a friend is going to (GET
// /friends/plans), by day, or one friend's (?friend=, from "N plans" on that friend's
// row; its chip shows everyone's again). Each row shows which friends are going and, when
// the user saved it too, their own state as a pill; a tap opens the event panel over the
// page (?event=). Friend requests waiting on the user are announced here too, since the
// Social tab's badge brings them to this tab first. Friends (?tab=friends): the user's own
// handle and invite, search as you type, the requests waiting on the user, their friends
// with how many plans each has, and the requests they sent. Friendship is mutual: nothing
// is shared until the other side accepts, and then only Going (a Maybe stays private).
//
// The lists are remembered for the session, so coming back shows them at once while the
// fresh ones load, and they follow every decision published on the event bus: an RSVP
// made in the panel, the deck or Chat shows here at once (eventBus.js). The logic that
// does not need React is in social.js.
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '../api.js'
import { getToken } from '../auth.js'
import { useAuth } from '../AuthContext.jsx'
import { undoNotForMe } from '../decisions.js'
import { applyEventChange, subscribeEventChanges } from '../eventBus.js'
import { DECISION_LABELS, categoryLabel, decisionState } from '../format.js'
import { useCardSignals } from '../signals.js'
import {
  filterPlans,
  friendError,
  inviteText,
  personState,
  planDays,
  planLine,
  planFriend,
  plansByFriend,
  plansLabel,
  refreshPlans,
  requestsLine,
  searchQuery,
  settlePlans,
} from '../social.js'
import Avatar from '../components/Avatar.jsx'
import Dropdown from '../components/Dropdown.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import FriendsGoing from '../components/FriendsGoing.jsx'
import Modal, { ModalHeader } from '../components/Modal.jsx'
import Segmented from '../components/Segmented.jsx'
import Thumbnail from '../components/Thumbnail.jsx'
import {
  BookmarkIcon, CheckIcon, ChevronIcon, ChevronRightIcon, CloseIcon, CopyIcon, DotsIcon, InfoIcon, PeopleIcon, PlusIcon,
  SearchIcon, UndoIcon,
} from '../components/icons.jsx'
import '../styles/social.css'

// --- What the page remembers between visits --------------------------------------------

// Per signed-in user (by token), in memory only: a reload starts from the backend.
// { plans, people, plansError, peopleError }: plans (the friends' plans, an array) and
// people are null until loaded; each error is the failed call's, for its words.
const remembered = new Map()
let mounted = 0

const EMPTY = { plans: null, people: null, plansError: null, peopleError: null }

// Decisions published while the page is not on screen, applied to what it remembers, so
// the next visit shows them at once (the page applies them itself while it is mounted).
subscribeEventChanges((change) => {
  if (mounted > 0) return
  const key = getToken()
  const saved = remembered.get(key)
  if (!saved?.plans) return
  const plans = applyEventChange(saved.plans, change)
  if (plans !== saved.plans) remembered.set(key, { ...saved, plans })
})

/** Everything the page shows, loaded together, remembered, and kept in step with the bus. */
function useSocialData() {
  const key = getToken()
  const [data, setData] = useState(() => {
    const saved = remembered.get(key)
    // Rows taken out of the plans since they were shown go now, not after the reload.
    return saved ? { ...saved, plans: saved.plans && settlePlans(saved.plans) } : EMPTY
  })

  const update = useCallback(
    (fn) =>
      setData((current) => {
        const next = fn(current)
        remembered.set(key, next)
        return next
      }),
    [key],
  )

  const loadPlans = useCallback(async () => {
    try {
      const { events } = await api.getFriendsPlans()
      update((current) => ({ ...current, plans: refreshPlans(current.plans, events), plansError: null }))
    } catch (err) {
      update((current) => ({ ...current, plansError: err }))
    }
  }, [update])

  const loadPeople = useCallback(async () => {
    try {
      const [friends, requests] = await Promise.all([api.getFriends(), api.getFriendRequests()])
      const people = { friends, incoming: requests.incoming ?? [], outgoing: requests.outgoing ?? [] }
      update((current) => ({ ...current, people, peopleError: null }))
      return people
    } catch (err) {
      update((current) => ({ ...current, peopleError: err }))
      return null
    }
  }, [update])

  useEffect(() => {
    mounted += 1
    loadPlans()
    loadPeople()
    // On screen, the page applies published decisions itself.
    const stop = subscribeEventChanges((change) =>
      update((current) => {
        const plans = applyEventChange(current.plans, change)
        return plans === current.plans ? current : { ...current, plans }
      }),
    )
    return () => {
      mounted -= 1
      stop()
    }
  }, [loadPlans, loadPeople, update])

  /** The panel changed an event: swap it in (it is published on the bus too). */
  const replaceEvent = useCallback(
    (id, next) =>
      update((current) =>
        current.plans && next ? { ...current, plans: current.plans.map((e) => (e.id === id ? next : e)) } : current,
      ),
    [update],
  )

  return { ...data, loadPlans, loadPeople, replaceEvent }
}

// --- Small pieces ----------------------------------------------------------------------

/** Text to the clipboard, with the old copy command where the Clipboard API is missing
 *  or refused (plain http, an old browser). */
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none'
    document.body.appendChild(area)
    area.select()
    let ok = false
    try {
      ok = document.execCommand('copy')
    } catch {
      ok = false
    }
    area.remove()
    return ok
  }
}

const onPhone = () => window.matchMedia?.('(max-width: 600px)').matches ?? false

/** "Copy invite": the phone's share sheet on phones, the clipboard elsewhere. */
function InviteButton({ username, className = '' }) {
  const [done, setDone] = useState(null) // 'copied' | 'failed' | null, briefly
  useEffect(() => {
    if (!done) return undefined
    const timer = setTimeout(() => setDone(null), done === 'copied' ? 1800 : 3200)
    return () => clearTimeout(timer)
  }, [done])

  async function invite() {
    const text = inviteText(username)
    if (onPhone() && typeof navigator.share === 'function') {
      try {
        await navigator.share({ text })
        return
      } catch (err) {
        if (err?.name === 'AbortError') return // the user closed the share sheet
      }
    }
    setDone((await copyText(text)) ? 'copied' : 'failed')
  }

  return (
    <>
      <button type="button" className={`btn social-invite ${className}`} onClick={invite}>
        {done === 'copied' ? <CheckIcon size={14} /> : <CopyIcon size={15} />}
        {done === 'copied' ? 'Copied' : done === 'failed' ? "Couldn't copy" : 'Copy invite'}
      </button>
      <span className="sr-only" role="status">
        {done === 'copied' ? 'Invite copied' : done === 'failed' ? 'Could not copy the invite' : ''}
      </span>
    </>
  )
}

/** A friendly box for an empty list or a failure: an icon, a line, a next step. */
function EmptyState({ icon, title, children, actions }) {
  return (
    <div className="social-empty fade-in">
      <div className="social-empty-mark" aria-hidden="true">
        {icon}
      </div>
      <p className="social-empty-title">{title}</p>
      {children && <p className="social-empty-text">{children}</p>}
      {actions && <div className="social-empty-actions">{actions}</div>}
    </div>
  )
}

// --- Plans -----------------------------------------------------------------------------

/** Placeholder rows the size of real ones, so the list does not jump when it arrives. */
function PlansSkeleton() {
  return (
    <div className="social-skeleton" aria-hidden="true">
      <div className="social-skel social-skel-day" />
      {[0, 1, 2].map((i) => (
        <div key={i} className="social-skel-row">
          <div className="social-skel social-skel-date" />
          <div className="social-skel-lines">
            <div className="social-skel social-skel-line" />
            <div className="social-skel social-skel-line social-skel-short" />
          </div>
        </div>
      ))}
    </div>
  )
}


/** One friend's plan: date block, title, time and place, the user's own state when they
 *  saved it too, the friends going. */
function PlanRow({ event, position, href, now }) {
  const ref = useRef(null)
  // Implicit signals: the plans list reports as the `list` surface (spec D11).
  useCardSignals(ref, { eventId: event.id, surface: 'list', position })
  const [undoing, setUndoing] = useState(false)
  const state = decisionState(event)

  async function undo() {
    setUndoing(true)
    try {
      await undoNotForMe(event) // publishes the restored event; the list follows the bus
    } catch {
      setUndoing(false)
    }
  }

  return (
    <li ref={ref} className={`social-row${state === 'dismissed' ? ' social-row-dismissed' : ''}`}>
      <div className="social-row-art">
        <Thumbnail event={event} size={52} />
      </div>
      <div className="social-row-main">
        {/* The title's link covers the whole row (::after), so anywhere opens the panel. */}
        <Link to={href} className="social-row-link" preventScrollReset>
          {event.title}
        </Link>
        <p className="social-row-line">
          {planLine(event, now)}
          {event.category && <span className="sr-only">. {categoryLabel(event.category)}</span>}
        </p>
      </div>
      <div className="social-row-side">
        {state && (
          <span className="social-row-state">
            <span className={`state-pill state-pill-${state}`}>
              {state === 'going' && <CheckIcon size={11} />}
              {state === 'liked' && <span aria-hidden="true">♥</span>}
              {DECISION_LABELS[state].state}
            </span>
            {state === 'dismissed' && event.dismissed && (
              <button type="button" className="btn btn-small btn-ghost social-undo" onClick={undo} disabled={undoing}>
                <UndoIcon size={13} />
                Undo
              </button>
            )}
          </span>
        )}
        <FriendsGoing event={event} compact />
      </div>
    </li>
  )
}

/** Friend requests waiting on the user, said on Plans too: the Social tab's badge brings
 *  the user to this tab first, and the requests themselves are on Friends. */
function RequestsNote({ incoming, onReview }) {
  const line = requestsLine(incoming)
  if (!line) return null
  return (
    <div className="social-requests-note fade-in">
      <Avatar username={incoming[0].username} size={32} />
      <p className="social-requests-text">{line}</p>
      <button type="button" className="btn btn-small btn-primary" onClick={onReview}>
        Review
      </button>
    </div>
  )
}

function PlansView({ data, friend, showEveryone, onAddFriends, onReviewRequests, eventHref }) {
  const { plans, plansError, people } = data
  const now = useMemo(() => new Date(), [plans]) // eslint-disable-line react-hooks/exhaustive-deps
  const shown = plans ? filterPlans(plans, friend) : null
  const days = shown ? planDays(shown, now) : []
  const hasFriends = (people?.friends?.length ?? 0) > 0
  let position = 0

  const addFriends = (
    <button type="button" className={`btn${hasFriends ? '' : ' btn-primary'}`} onClick={onAddFriends}>
      <PlusIcon size={15} />
      Add friends
    </button>
  )
  // For anyone who comes here for their own plans: those moved to Saved.
  const savedLink = (
    <Link to="/saved" className="btn" viewTransition>
      <BookmarkIcon size={15} />
      Your saved events
    </Link>
  )

  return (
    <section aria-label="Friends' plans">
      {people && <RequestsNote incoming={people.incoming} onReview={onReviewRequests} />}

      {/* One friend's plans, from "N plans" on their row; the chip's x shows everyone's again. */}
      {friend && plans && (
        <div className="social-chips" role="group" aria-label="Showing">
          <button type="button" className="chip social-chip-friend" aria-pressed="true" onClick={showEveryone}>
            @{friend}
            <span className="social-chip-count">{shown.length}</span>
            <CloseIcon size={12} />
            <span className="sr-only">, show every friend's plans</span>
          </button>
        </div>
      )}

      {plansError && !plans && (
        <EmptyState
          icon={<PeopleIcon size={22} />}
          title="We couldn't load your friends' plans."
          actions={
            <button type="button" className="btn" onClick={data.loadPlans}>
              Try again
            </button>
          }
        >
          {friendError(plansError)}
        </EmptyState>
      )}
      {!plans && !plansError && (
        <>
          <p className="sr-only" role="status">
            Loading your friends' plans…
          </p>
          <PlansSkeleton />
        </>
      )}
      {plansError && plans && (
        <p className="social-notice" role="status">
          Your friends' plans didn't refresh.{' '}
          <button type="button" className="social-link-button" onClick={data.loadPlans}>
            Try again
          </button>
        </p>
      )}

      {shown && shown.length === 0 && friend && (
        <EmptyState
          icon={<PeopleIcon size={22} />}
          title={`No plans from @${friend} right now`}
          actions={
            <button type="button" className="btn" onClick={showEveryone}>
              Show every friend's plans
            </button>
          }
        >
          When they say they're going to something, it shows up here.
        </EmptyState>
      )}
      {shown && shown.length === 0 && !friend && (
        <EmptyState
          icon={<PeopleIcon size={22} />}
          title={hasFriends ? 'No plans from your friends yet' : 'See where your friends are going'}
          actions={
            <>
              {addFriends}
              {savedLink}
            </>
          }
        >
          {hasFriends
            ? "When a friend says they're going to something, it shows up here. Your own plans are in Saved."
            : "Add friends and the events they're going to show up here. Your own plans are in Saved."}
        </EmptyState>
      )}

      {days.map((group) => (
        <section key={group.key} className="social-day" aria-labelledby={`social-day-${group.key}`}>
          <h2 className="social-day-head" id={`social-day-${group.key}`}>
            {group.title}
            {group.subtitle && <span className="social-day-sub">{group.subtitle}</span>}
          </h2>
          <ul className="social-rows">
            {group.events.map((event) => {
              const row = <PlanRow key={event.id} event={event} position={position} href={eventHref(event.id)} now={now} />
              position += 1
              return row
            })}
          </ul>
        </section>
      ))}
    </section>
  )
}

// --- Friends ---------------------------------------------------------------------------

function PersonRow({ username, detail, children, as: Tag = 'li', className = '' }) {
  return (
    <Tag className={`social-person ${className}`}>
      <Avatar username={username} size={36} />
      <div className="social-person-main">
        <span className="social-person-name">@{username}</span>
        {detail && <span className="social-person-detail">{detail}</span>}
      </div>
      <div className="social-person-actions">{children}</div>
    </Tag>
  )
}

/** The user's own handle, how friends find them, with the invite beside it. */
function MeRow({ username }) {
  return (
    <PersonRow as="div" className="social-me" username={username} detail="Your username">
      <InviteButton username={username} />
    </PersonRow>
  )
}

/** "4 plans" on a friend's row: a way to their plans on the Plans tab. */
function FriendPlans({ username, count, onShow }) {
  if (!count) return plansLabel(count)
  return (
    <button type="button" className="social-person-plans" onClick={() => onShow(username)}>
      {plansLabel(count)}
      <ChevronRightIcon size={13} />
      <span className="sr-only">: see where @{username} is going</span>
    </button>
  )
}

/** The overflow menu on a friend's row: Remove, behind a confirmation. */
function FriendMenu({ username, onRemove }) {
  return (
    <Dropdown
      label={<DotsIcon size={16} />}
      ariaLabel={`More for @${username}`}
      buttonClassName="icon-btn social-more"
      align="right"
      menuClassName="social-menu"
    >
      {(close) => (
        <button
          type="button"
          className="menu-item social-menu-danger"
          onClick={() => {
            close()
            onRemove(username)
          }}
        >
          <CloseIcon size={14} />
          Remove friend
        </button>
      )}
    </Dropdown>
  )
}

function FriendsView({ data, username, searchRef, onChanged, onShowPlans }) {
  const { people, peopleError, plans } = data
  const [text, setText] = useState('')
  const query = searchQuery(text)
  const [results, setResults] = useState({ query: '', list: null, error: null })
  const [searchNonce, setSearchNonce] = useState(0)
  const [busy, setBusy] = useState(null) // the username being acted on
  const [message, setMessage] = useState(null) // { kind: 'error' | 'ok', text }
  const [sentOpen, setSentOpen] = useState(false)
  const [confirming, setConfirming] = useState(null) // the friend about to be removed
  const confirmTitle = useId()
  const sentId = useId()

  // What the last action said belongs to it: a new search replaces it, and good news
  // steps aside after a few seconds (a failure stays until the next action).
  useEffect(() => {
    setMessage((current) => (current?.kind === 'ok' ? null : current))
  }, [query])
  useEffect(() => {
    if (message?.kind !== 'ok') return undefined
    const timer = setTimeout(() => setMessage(null), 6000)
    return () => clearTimeout(timer)
  }, [message])

  // Search as you type: a quarter of a second after the last key, the latest query only.
  useEffect(() => {
    if (!query) {
      setResults({ query: '', list: null, error: null })
      return undefined
    }
    let live = true
    const timer = setTimeout(async () => {
      try {
        const list = await api.searchUsers(query)
        if (live) setResults({ query, list, error: null })
      } catch (err) {
        if (live) setResults({ query, list: null, error: err })
      }
    }, 250)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [query, searchNonce])

  // How many of the friends' plans each friend is going to.
  const planCounts = useMemo(() => plansByFriend(plans ?? []), [plans])

  /** One friends call, then everything that depends on it reloads. */
  async function act(name, call, success) {
    setBusy(name)
    setMessage(null)
    try {
      await call()
      setMessage(success ? { kind: 'ok', text: success } : null)
      await onChanged()
      if (query) setSearchNonce((n) => n + 1)
    } catch (err) {
      setMessage({ kind: 'error', text: friendError(err, name) })
    } finally {
      setBusy(null)
    }
  }

  const add = (name) => act(name, () => api.addFriend(name), `Request sent to @${name}.`)
  const accept = (name) => act(name, () => api.addFriend(name), `You and @${name} are friends now. Their plans show under Friends' plans.`)
  const decline = (name) => act(name, () => api.removeFriend(name), `Declined @${name}'s request.`)
  const cancel = (name) => act(name, () => api.removeFriend(name), `Request to @${name} cancelled.`)
  const remove = (name) => act(name, () => api.removeFriend(name), `@${name} is no longer your friend.`)

  const searching = text.trim() !== ''
  const pending = searching && query && results.query !== query && !results.error

  return (
    <section aria-label="Friends">
      {username && <MeRow username={username} />}
      <div className="social-search">
        <SearchIcon size={16} />
        <input
          ref={searchRef}
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Find people by username"
          aria-label="Find people by username"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          maxLength={21}
        />
        {text && (
          <button type="button" className="social-search-clear" aria-label="Clear search" onClick={() => setText('')}>
            <CloseIcon size={14} />
          </button>
        )}
      </div>
      <p className="social-privacy">
        <InfoIcon size={14} />
        Friends see events you're going to. Maybe stays private.
      </p>

      {message && (
        <p className={`social-notice${message.kind === 'error' ? ' social-notice-error' : ''}`} role={message.kind === 'error' ? 'alert' : 'status'}>
          {message.text}
        </p>
      )}

      {searching && (
        <div className="social-results" aria-live="polite">
          {!query && <p className="social-hint-text">Usernames are letters, digits and underscores.</p>}
          {pending && <p className="social-hint-text">Searching…</p>}
          {results.error && results.query === query && (
            <p className="social-notice social-notice-error" role="alert">
              {friendError(results.error)}{' '}
              <button type="button" className="social-link-button" onClick={() => setSearchNonce((n) => n + 1)}>
                Try again
              </button>
            </p>
          )}
          {results.list && results.query === query && results.list.length === 0 && (
            <EmptyState
              icon={<SearchIcon size={20} />}
              title={`No one called @${query} yet`}
              actions={username && <InviteButton username={username} />}
            >
              Check the spelling, or send them your invite so they can join.
            </EmptyState>
          )}
          {results.list && results.query === query && results.list.length > 0 && (
            <>
              <h2 className="social-section-head">
                People <span className="social-count">{results.list.length}</span>
              </h2>
              <ul className="social-people">
                {results.list.map((person) => {
                  const state = personState(person)
                  const isBusy = busy === person.username
                  return (
                    <PersonRow
                      key={person.username}
                      username={person.username}
                      detail={
                        state === 'friends' ? 'Friends' : state === 'sent' ? 'Request sent' : state === 'incoming' ? 'Wants to be friends' : null
                      }
                    >
                      {state === 'add' && (
                        <button type="button" className="btn btn-small btn-primary" disabled={isBusy} onClick={() => add(person.username)}>
                          <PlusIcon size={13} />
                          Add
                        </button>
                      )}
                      {state === 'incoming' && (
                        <button type="button" className="btn btn-small btn-primary" disabled={isBusy} onClick={() => accept(person.username)}>
                          Accept
                        </button>
                      )}
                      {state === 'sent' && (
                        <button type="button" className="btn btn-small btn-ghost" disabled={isBusy} onClick={() => cancel(person.username)}>
                          Cancel request
                        </button>
                      )}
                      {state === 'friends' && <CheckIcon size={16} />}
                    </PersonRow>
                  )
                })}
              </ul>
            </>
          )}
        </div>
      )}

      {!searching && peopleError && !people && (
        <EmptyState
          icon={<PeopleIcon size={22} />}
          title="We couldn't load your friends."
          actions={
            <button type="button" className="btn" onClick={onChanged}>
              Try again
            </button>
          }
        >
          {friendError(peopleError)}
        </EmptyState>
      )}
      {!searching && !people && !peopleError && (
        <div className="social-skeleton" aria-hidden="true">
          {[0, 1, 2].map((i) => (
            <div key={i} className="social-skel-row social-skel-person">
              <div className="social-skel social-skel-avatar" />
              <div className="social-skel-lines">
                <div className="social-skel social-skel-line social-skel-short" />
              </div>
            </div>
          ))}
        </div>
      )}

      {!searching && people && (
        <>
          {people.incoming.length > 0 && (
            <section className="social-block" aria-labelledby="social-requests">
              <h2 className="social-section-head" id="social-requests">
                Requests <span className="social-count social-count-hot">{people.incoming.length}</span>
              </h2>
              <ul className="social-people">
                {people.incoming.map((person) => (
                  <PersonRow key={person.username} username={person.username} detail="Wants to be friends">
                    <button
                      type="button"
                      className="btn btn-small btn-primary"
                      disabled={busy === person.username}
                      onClick={() => accept(person.username)}
                    >
                      Accept
                    </button>
                    <button
                      type="button"
                      className="btn btn-small btn-ghost"
                      disabled={busy === person.username}
                      onClick={() => decline(person.username)}
                    >
                      Decline
                    </button>
                  </PersonRow>
                ))}
              </ul>
            </section>
          )}

          <section className="social-block" aria-labelledby="social-friends">
            <h2 className="social-section-head" id="social-friends">
              Friends {people.friends.length > 0 && <span className="social-count">{people.friends.length}</span>}
            </h2>
            {people.friends.length === 0 ? (
              <EmptyState icon={<PeopleIcon size={22} />} title="No friends yet">
                {people.outgoing.length > 0
                  ? `You've asked ${people.outgoing.length === 1 ? '1 person' : `${people.outgoing.length} people`}. Once they accept, you'll see each other's plans.`
                  : "Search for someone's username above, or copy your invite and send it. Once they accept, you'll see each other's plans."}
              </EmptyState>
            ) : (
              <ul className="social-people">
                {people.friends.map((person) => (
                  <PersonRow
                    key={person.username}
                    username={person.username}
                    detail={<FriendPlans username={person.username} count={planCounts.get(person.username)} onShow={onShowPlans} />}
                  >
                    <FriendMenu username={person.username} onRemove={setConfirming} />
                  </PersonRow>
                ))}
              </ul>
            )}
          </section>

          {people.outgoing.length > 0 && (
            <section className="social-block">
              <button
                type="button"
                className="social-disclosure"
                aria-expanded={sentOpen}
                aria-controls={sentId}
                onClick={() => setSentOpen((open) => !open)}
              >
                Sent requests <span className="social-count">{people.outgoing.length}</span>
                <ChevronIcon size={14} />
              </button>
              {sentOpen && (
                <ul className="social-people fade-in" id={sentId}>
                  {people.outgoing.map((person) => (
                    <PersonRow key={person.username} username={person.username} detail="Waiting for them to accept">
                      <button
                        type="button"
                        className="btn btn-small btn-ghost"
                        disabled={busy === person.username}
                        onClick={() => cancel(person.username)}
                      >
                        Cancel request
                      </button>
                    </PersonRow>
                  ))}
                </ul>
              )}
            </section>
          )}
        </>
      )}

      <Modal open={confirming !== null} onClose={() => setConfirming(null)} labelledBy={confirmTitle} variant="center">
        <ModalHeader title={`Remove @${confirming ?? ''}?`} id={confirmTitle} onClose={() => setConfirming(null)} />
        <div className="modal-body">
          <p className="social-confirm-text">
            You'll stop seeing each other's plans. We won't tell them, and you can add each other again later.
          </p>
        </div>
        <div className="modal-foot">
          <button type="button" className="btn" onClick={() => setConfirming(null)}>
            Keep friend
          </button>
          <button
            type="button"
            className="btn btn-danger"
            onClick={() => {
              const name = confirming
              setConfirming(null)
              remove(name)
            }}
          >
            Remove
          </button>
        </div>
      </Modal>
    </section>
  )
}

// --- The page --------------------------------------------------------------------------

export default function Social() {
  const { session, setIncomingRequests } = useAuth()
  const [params, setParams] = useSearchParams()
  const data = useSocialData()
  const tab = params.get('tab') === 'friends' ? 'friends' : 'plans'
  const friend = planFriend(params.get('friend'))
  const panel = useOpenEvent(data.plans)
  const searchRef = useRef(null)
  const [focusSearch, setFocusSearch] = useState(false)
  const incoming = data.people ? data.people.incoming.length : session.incomingRequests

  // The badge follows the requests this page loaded, with no extra call to /me.
  useEffect(() => {
    if (data.people) setIncomingRequests(data.people.incoming.length)
  }, [data.people, setIncomingRequests])

  // "Add friends" lands in the search box.
  useEffect(() => {
    if (tab !== 'friends' || !focusSearch) return
    searchRef.current?.focus()
    setFocusSearch(false)
  }, [tab, focusSearch])

  function setTab(next) {
    setParams(
      (p) => {
        if (next === 'friends') p.set('tab', 'friends')
        else p.delete('tab')
        p.delete('friend')
        p.delete('who') // the old All · Mine · Friends' filter (App.jsx sends ?who=mine to Saved)
        return p
      },
      { replace: true, preventScrollReset: true },
    )
  }

  /** The friend's chip: every friend's plans again. */
  function showEveryone() {
    setParams(
      (p) => {
        p.delete('friend')
        p.delete('who')
        return p
      },
      { replace: true, preventScrollReset: true },
    )
  }

  /** "N plans" on a friend's row: Plans, showing only theirs. */
  function showFriendPlans(name) {
    setParams(
      (p) => {
        p.delete('tab')
        p.delete('who')
        p.set('friend', name)
        return p
      },
      { replace: true },
    )
  }

  const eventHref = (id) => {
    const next = new URLSearchParams(params)
    next.set('event', String(id))
    return `?${next}`
  }

  /** After a friends action: who is a friend changed, so the friends' plans did too. */
  const onFriendsChanged = useCallback(async () => {
    await Promise.all([data.loadPeople(), data.loadPlans()])
  }, [data.loadPeople, data.loadPlans]) // eslint-disable-line react-hooks/exhaustive-deps

  const tabs = [
    { value: 'plans', label: "Friends' plans" },
    {
      value: 'friends',
      label: (
        <>
          Friends
          {incoming > 0 && (
            <>
              <span className="social-tab-badge" aria-hidden="true">
                {incoming > 9 ? '9+' : incoming}
              </span>
              <span className="sr-only">, {incoming === 1 ? '1 request' : `${incoming} requests`}</span>
            </>
          )}
        </>
      ),
    },
  ]

  return (
    <div className="social">
      {/* The handle and the invite live on Friends, where people are found; the head stays
          short so the plans start high on a phone. */}
      <div className="page-head social-head">
        {/* Named, and its text fixed for the page, so changing pages slides titles cleanly. */}
        <div style={{ viewTransitionName: 'page-title-social', viewTransitionClass: 'page-title' }}>
          <h1>Social</h1>
          <p className="subtitle">See where your friends are going.</p>
        </div>
      </div>

      <Segmented className="social-tabs" ariaLabel="Social" value={tab} onChange={setTab} options={tabs} />

      {tab === 'plans' ? (
        <PlansView
          data={data}
          friend={friend}
          showEveryone={showEveryone}
          eventHref={eventHref}
          onAddFriends={() => {
            setFocusSearch(true)
            setTab('friends')
          }}
          onReviewRequests={() => setTab('friends')}
        />
      ) : (
        <FriendsView
          data={data}
          username={session.username}
          searchRef={searchRef}
          onChanged={onFriendsChanged}
          onShowPlans={showFriendPlans}
        />
      )}

      {/* Waits for the plans, so a shared ?event= link does not say "not in the list" while they load. */}
      <EventPanel
        variant="overlay"
        open={panel.isOpen && data.plans !== null}
        event={panel.event}
        onChange={(next) => panel.event && data.replaceEvent(panel.event.id, next)}
        onClose={panel.close}
      />
    </div>
  )
}
