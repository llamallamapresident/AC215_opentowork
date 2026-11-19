// Chat (/chat): the assistant (spec D7, 4.5). The user asks in plain words; POST /ask
// plans the search, gathers candidates from two channels (Pecking Order's taste ranking
// and retrieval over the question) and answers with a few picks, each labelled with the
// channel it came from, plus the rest of each channel in two More rows. With no model
// behind llm-service it still answers, from keywords and the user's taste (no_model).
//
// The page is full height: the transcript scrolls, the composer stays at the bottom
// (above the tab bar on phones, which hides while the user types). An answer's filters
// show as chips; removing one asks again with the same question and turns and the plan
// minus that chip (replan: false), as a new block headed "Without “…”". Cards decide
// through decisions.js like everywhere else, and every decision published on the event
// bus reaches the cards here, on screen or not. Chat sends no implicit signals (D11).
//
// The conversation lives in a small store in this module, per account, mirrored to
// sessionStorage (chat.js), so it survives switching pages and reloads, and an answer
// that arrives while the user is on another page is not lost.
//
// The page is /chat, not /ask: behind the Kubernetes Ingress the /ask prefix goes to the
// backend API (k8s/60-ingress.yaml), so a page at /ask would never reach the app on a reload.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useSearchParams } from 'react-router-dom'
import api from '../api.js'
import { getEmail } from '../auth.js'
import { useAuth } from '../AuthContext.jsx'
import { subscribeEventChanges } from '../eventBus.js'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import AssistantTurn from '../components/chat/AssistantTurn.jsx'
import Composer from '../components/chat/Composer.jsx'
import { BirdIcon, InfoIcon, PlusIcon, SparkleIcon } from '../components/icons.jsx'
import {
  NO_MODEL_BANNER,
  SUGGESTIONS,
  answerText,
  applyToEntries,
  chatErrorText,
  chipRequest,
  conversationEvents,
  entryId,
  loadConversation,
  questionRequest,
  saveConversation,
  withoutHeading,
} from '../chat.js'
import '../styles/chat.css'

// --- The conversation store ----------------------------------------------------------------

const conversations = new Map() // account -> entries
const drafts = new Map() // account -> the unsent question
const listeners = new Set()
const NONE = []

function entriesOf(user) {
  if (!user) return NONE
  if (!conversations.has(user)) conversations.set(user, loadConversation(user))
  return conversations.get(user)
}

function setEntries(user, update) {
  if (!user) return
  const current = entriesOf(user)
  const next = typeof update === 'function' ? update(current) : update
  if (next === current) return
  conversations.set(user, next)
  saveConversation(user, next)
  for (const listener of listeners) listener()
}

function subscribe(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

// A decision made anywhere (the deck, Catalog, the daily picks) reaches this account's
// cards here too, so going back to Chat never shows a stale "I'll go".
subscribeEventChanges((change) => {
  const user = getEmail()
  if (user) setEntries(user, (entries) => applyToEntries(entries, change))
})

/** Fill in an answer once it arrives. Nothing happens if the user started a new chat. */
function settle(user, id, patch) {
  setEntries(user, (entries) =>
    entries.some((entry) => entry.id === id)
      ? entries.map((entry) => (entry.id === id ? { ...entry, pending: false, ...patch } : entry))
      : entries,
  )
}

/** Send `request` for the pending entry `id`. */
function send(user, id, request) {
  api.ask(request).then(
    (result) => settle(user, id, { result, error: null }),
    (err) => settle(user, id, { error: chatErrorText(err) }),
  )
}

// --- The page ----------------------------------------------------------------------------------

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

function EmptyChat({ onAsk }) {
  return (
    <div className="chat-empty">
      <span className="chat-empty-bird" aria-hidden="true">
        <BirdIcon size={30} />
      </span>
      <h2 className="chat-empty-title">What are you in the mood for?</h2>
      <p className="chat-empty-lead">Ask about a topic, a day or a school, and I'll pick from what's coming up.</p>
      <ul className="chat-suggestions" aria-label="Try asking">
        {SUGGESTIONS.map((text) => (
          <li key={text}>
            <button type="button" className="chip chat-suggestion" onClick={() => onAsk(text)}>
              {text}
            </button>
          </li>
        ))}
      </ul>
      <p className="chat-privacy">
        <InfoIcon size={14} />
        Answers use your Yardbird taste profile.
      </p>
    </div>
  )
}

export default function Chat() {
  const { session } = useAuth()
  const user = session?.email ?? ''
  const entries = useSyncExternalStore(subscribe, () => entriesOf(user))
  const [draft, setDraftState] = useState(() => drafts.get(user) ?? '')
  const [announcement, setAnnouncement] = useState('')
  const [, setParams] = useSearchParams()
  const scroller = useRef(null)
  const input = useRef(null)
  const busy = entries.some((entry) => entry.pending)

  const events = useMemo(() => conversationEvents(entries), [entries])
  const panel = useOpenEvent(events)

  function setDraft(text) {
    drafts.set(user, text)
    setDraftState(text)
  }

  /** Add a pending answer (after the user's bubble, when there is one) and send. */
  function start(request, { userText = null, heading = null } = {}) {
    const id = entryId()
    const pending = { id, role: 'assistant', question: request.question, history: request.history, heading, request, pending: true, startedAt: Date.now() }
    setEntries(user, (list) => [...list, ...(userText ? [{ id: entryId(), role: 'user', text: userText }] : []), pending])
    send(user, id, request)
  }

  function ask(text) {
    const question = text.trim()
    if (!question || busy) return
    start(questionRequest(entries, question), { userText: question })
    setDraft('')
  }

  function removeChip(entry, chip) {
    if (busy) return
    start(chipRequest(entry, chip), { heading: withoutHeading(chip) })
  }

  function retry(entry) {
    if (busy || !entry.request) return
    setEntries(user, (list) => list.map((e) => (e.id === entry.id ? { ...e, error: null, pending: true, startedAt: Date.now() } : e)))
    send(user, entry.id, entry.request)
  }

  function newChat() {
    setEntries(user, [])
    setAnnouncement('Started a new chat.')
    input.current?.focus()
  }

  const openEvent = (id) =>
    setParams((params) => {
      params.set('event', String(id))
      return params
    })
  const openPicks = () =>
    setParams((params) => {
      params.set('picks', '1')
      return params
    })
  // The panel's own decisions arrive here before the bus has them (the heart flips first).
  const applyLocal = (change) => change && setEntries(user, (list) => applyToEntries(list, change))

  // Scrolling. A new question scrolls to the bottom, where its answer is loading; an
  // answer that arrives scrolls so its question starts at the top of the view, the
  // answer right under it, since the answer is often taller than the screen (a chip
  // edit has no question of its own: the answer itself goes to the top). Opening the
  // page shows the end of the conversation.
  const pendingIds = useRef(new Set())
  const firstRender = useRef(true)
  useLayoutEffect(() => {
    const box = scroller.current
    if (!box) return
    const behavior = firstRender.current || reduceMotion() ? 'auto' : 'smooth'
    const arrived = entries.find((entry) => pendingIds.current.has(entry.id) && !entry.pending)
    const nowPending = new Set(entries.filter((entry) => entry.pending).map((entry) => entry.id))
    const added = [...nowPending].some((id) => !pendingIds.current.has(id))
    pendingIds.current = nowPending
    if (firstRender.current) {
      firstRender.current = false
      box.scrollTo({ top: box.scrollHeight, behavior })
    } else if (added) {
      box.scrollTo({ top: box.scrollHeight, behavior })
    } else if (arrived) {
      const at = entries.indexOf(arrived)
      const asked = entries[at - 1]?.role === 'user' ? entries[at - 1] : null
      const block = (asked && box.querySelector(`[data-entry="${asked.id}"]`)) || box.querySelector(`[data-entry="${arrived.id}"]`)
      if (block) {
        const top = block.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 12
        box.scrollTo({ top, behavior })
      }
      if (arrived.result) {
        const n = arrived.result.picks?.length ?? 0
        const offline = arrived.result.status === 'no_model' ? `${NO_MODEL_BANNER}.` : ''
        setAnnouncement([offline, answerText(arrived.result), n ? `${n} ${n === 1 ? 'event' : 'events'}.` : ''].filter(Boolean).join(' '))
      } else if (arrived.error) setAnnouncement(arrived.error)
    }
  }, [entries])

  // Whoever reads the latest answer stays at the end when the view gets shorter (the
  // composer grows with a long question, a phone keyboard opens).
  useEffect(() => {
    const box = scroller.current
    if (!box || typeof ResizeObserver !== 'function') return undefined
    let atEnd = true
    const onScroll = () => {
      atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 32
    }
    const observer = new ResizeObserver(() => {
      if (atEnd) box.scrollTop = box.scrollHeight
    })
    box.addEventListener('scroll', onScroll, { passive: true })
    observer.observe(box)
    return () => {
      box.removeEventListener('scroll', onScroll)
      observer.disconnect()
    }
  }, [])

  // Another account signing in on this tab sees its own chat and draft.
  useEffect(() => {
    setDraftState(drafts.get(user) ?? '')
  }, [user])

  const latestAnswer = entries.findLast?.((entry) => entry.role === 'assistant')?.id

  return (
    <div className="chat-page">
      <header className="chat-head">
        <h1 className="chat-title" style={{ viewTransitionName: 'page-title-chat', viewTransitionClass: 'page-title' }}>
          Chat
        </h1>
        <div className="chat-head-actions">
          <button type="button" className="btn btn-small chat-head-btn" onClick={openPicks}>
            <SparkleIcon size={13} />
            Today's picks
          </button>
          <button type="button" className="btn btn-small chat-head-btn" onClick={newChat} disabled={entries.length === 0}>
            <PlusIcon size={14} />
            New chat
          </button>
        </div>
      </header>

      <div className="chat-scroll" ref={scroller}>
        {/* A log, but quiet: the status line below announces each answer in a sentence,
            rather than every card in it. */}
        <div className="chat-thread" role="log" aria-label="Conversation" aria-live="off">
          {entries.length === 0 ? (
            <EmptyChat onAsk={ask} />
          ) : (
            entries.map((entry) =>
              entry.role === 'user' ? (
                <div key={entry.id} className="chat-turn chat-turn-user" data-entry={entry.id}>
                  <p className="chat-bubble">
                    <span className="sr-only">You asked: </span>
                    {entry.text}
                  </p>
                </div>
              ) : (
                <div key={entry.id} data-entry={entry.id}>
                  <AssistantTurn
                    entry={entry}
                    latest={entry.id === latestAnswer}
                    busy={busy}
                    onOpen={openEvent}
                    onLocal={applyLocal}
                    onRemoveChip={removeChip}
                    onAsk={ask}
                    onRetry={retry}
                  />
                </div>
              ),
            )
          )}
        </div>
      </div>

      <div className="chat-dock">
        <Composer ref={input} value={draft} onChange={setDraft} onSend={ask} busy={busy} />
      </div>
      <p className="sr-only" role="status" aria-live="polite">
        {announcement}
      </p>

      <EventPanel
        variant="overlay"
        open={panel.isOpen}
        event={panel.event}
        onChange={applyLocal}
        onClose={panel.close}
        signalSurface={null}
      />
    </div>
  )
}
