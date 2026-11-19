// The one overlay primitive: a dialog over the page, portaled to <body>. The event
// panel's overlay, the Catalog filter sheet, the daily picks and every confirmation use
// it, so they all open, trap focus and close the same way.
//
//   <Modal open={open} onClose={close} label="Filters" variant="sheet">…</Modal>
//
// Variants: `center`, a card centred on the screen, at most 480px wide; `sheet`, a side
// sheet from the right on wide screens and a bottom sheet on phones (600px and under);
// `fullscreen-mobile`, the centred card on wide screens and the whole screen on phones.
// `className` goes on the dialog, to size or pad it (an area's own stylesheet).
//
// While open: it is announced as a modal dialog (`label`, or `labelledBy` naming the
// element that titles it); focus moves to `initialFocusRef` or else to the dialog
// itself, never to a button that commits something; Tab cycles inside it; Escape and a
// click on the backdrop (unless closeOnBackdrop is false) call onClose; the page behind
// is inert and does not scroll. On close, focus goes back to where it was. It eases in
// and out (Dropdown's closed/open/closing pattern) and only fades for viewers who ask
// for reduced motion. isModalOpen() tells window-level key handlers (the deck's arrows)
// to stand down.
//
// Inside, ModalHeader gives a title with a close button; .modal-body and .modal-foot
// (styles.css) give padded content and a footer that stays in view while it scrolls.
import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { CloseIcon } from './icons.jsx'

// Open modals, innermost last. Only the innermost one listens to keys and takes focus.
const stack = []

// How many dialogs a Modal is rendered inside. A confirmation opened from a sheet sits
// above the sheet even when both open in one commit, where React sets up the inner one
// first.
const Depth = createContext(0)

/** True while any Modal is open (not while one is closing): window-level key handlers
 *  check it so a key meant for the dialog never acts on the page behind. */
export function isModalOpen() {
  return stack.length > 0
}

const FOCUSABLE = [
  'a[href]', 'area[href]', 'button:not([disabled])', 'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])', 'textarea:not([disabled])', 'iframe', 'audio[controls]', 'video[controls]',
  '[contenteditable]:not([contenteditable="false"])', '[tabindex]:not([tabindex="-1"])',
].join(',')

/** What Tab can reach inside `container`, in order. */
function focusables(container) {
  return [...container.querySelectorAll(FOCUSABLE)].filter(
    (el) => !el.closest('[inert], [hidden]') && (typeof el.checkVisibility !== 'function' || el.checkVisibility()),
  )
}

// Everything else on <body> is made inert under the innermost dialog: no focus, no
// clicks, nothing for a screen reader. Only what this module made inert is undone.
const inerted = new Set()
function syncInert() {
  for (const el of inerted) el.removeAttribute('inert')
  inerted.clear()
  const top = stack[stack.length - 1]
  if (!top) return
  for (const el of document.body.children) {
    if (el === top.root || el.hasAttribute('inert') || ['SCRIPT', 'STYLE', 'TEMPLATE'].includes(el.tagName)) continue
    el.setAttribute('inert', '')
    inerted.add(el)
  }
}

// The page behind stops scrolling. Hiding the scrollbar would widen the page by its
// width (a classic scrollbar on Windows), so the body is padded by as much meanwhile.
let scrollLock = null
function lockScroll() {
  if (scrollLock) return
  const { body } = document
  const gap = window.innerWidth - document.documentElement.clientWidth
  scrollLock = { overflow: body.style.overflow, paddingRight: body.style.paddingRight }
  body.style.overflow = 'hidden'
  if (gap > 0) body.style.paddingRight = `${gap}px`
}
function unlockScroll() {
  if (!scrollLock) return
  document.body.style.overflow = scrollLock.overflow
  document.body.style.paddingRight = scrollLock.paddingRight
  scrollLock = null
}

// Keys and focus that land outside the innermost dialog: focus lost to <body> (the
// element that had it went away), or a browser without `inert`. Listened for on the
// document while any modal is open, in the capture phase, so they never reach the page
// behind (the deck's arrow keys would like or dismiss the card under the dialog).
function onDocumentKeyDown(e) {
  const top = stack[stack.length - 1]
  if (!top || top.root.contains(e.target)) return
  e.stopPropagation()
  if (e.key === 'Escape') top.requestClose()
  else if (e.key === 'Tab') {
    e.preventDefault()
    ;(focusables(top.dialog)[0] ?? top.dialog).focus()
  }
}
function onDocumentFocusIn(e) {
  const top = stack[stack.length - 1]
  if (top && !top.root.contains(e.target)) top.dialog.focus({ preventScroll: true })
}

function push(entry) {
  if (stack.length === 0) {
    document.addEventListener('keydown', onDocumentKeyDown, true)
    document.addEventListener('focusin', onDocumentFocusIn)
    lockScroll()
  }
  // Above every dialog it is not nested in deeper than; among equals, the newest on top.
  let i = stack.length
  while (i > 0 && stack[i - 1].depth > entry.depth) i -= 1
  stack.splice(i, 0, entry)
  syncInert()
}

function pull(entry) {
  const i = stack.indexOf(entry)
  if (i >= 0) stack.splice(i, 1)
  syncInert()
  if (stack.length === 0) {
    document.removeEventListener('keydown', onDocumentKeyDown, true)
    document.removeEventListener('focusin', onDocumentFocusIn)
    unlockScroll()
  }
}

// How long a close waits for the exit animation before unmounting anyway: where
// animations do not run (tests, a browser that skips them), animationend never comes.
const CLOSE_FALLBACK_MS = 400

export default function Modal({
  open,
  onClose,
  label,
  labelledBy,
  variant = 'center',
  initialFocusRef,
  closeOnBackdrop = true,
  className = '',
  children,
}) {
  // closed -> open -> closing (playing the exit animation) -> closed
  const [phase, setPhase] = useState(open ? 'open' : 'closed')
  // What had focus when it opened, read before the dialog exists (an autoFocus field
  // inside it takes focus before any effect runs), to hand focus back to on close.
  const opener = useRef(open ? document.activeElement : null)
  if (open && phase !== 'open') {
    opener.current = document.activeElement
    setPhase('open')
  }
  if (!open && phase === 'open') setPhase('closing')

  // While it plays out, the closing dialog keeps showing what it last showed: the page
  // may already have cleared what it was about (?event= is gone, so is the event).
  const shown = useRef(children)
  if (open) shown.current = children

  const depth = useContext(Depth)
  const rootRef = useRef(null)
  const dialogRef = useRef(null)
  const pressedOnBackdrop = useRef(false)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  // Modal while open: on the stack, the page inert and still, focus inside. Undone the
  // moment it starts closing, so the page is usable during the exit animation.
  const active = phase === 'open'
  useLayoutEffect(() => {
    if (!active) return undefined
    const dialog = dialogRef.current
    const entry = { root: rootRef.current, dialog, depth, requestClose: () => onCloseRef.current?.() }
    const returnTo = opener.current
    // Opened from a menu item (Social's "Remove friend…"), the opener is gone with the
    // menu by the time the dialog closes: focus goes back to the menu's button instead.
    const menuButton = returnTo?.closest?.('.dropdown')?.querySelector('.dropdown-button') ?? null
    push(entry)
    // initialFocusRef, else whatever inside already took focus (an autoFocus field),
    // else the dialog itself. Only the innermost dialog takes it.
    const start = initialFocusRef?.current ?? (dialog.contains(document.activeElement) ? null : dialog)
    if (stack[stack.length - 1] === entry) start?.focus({ preventScroll: true })
    return () => {
      pull(entry)
      // Back to what opened it, unless focus has moved on to something else. Once the
      // commit is over: this cleanup runs in the middle of one, and React puts focus
      // back where it was when a commit moves it while that element is still there
      // (the closing dialog is, for its exit animation).
      queueMicrotask(() => {
        const current = document.activeElement
        const stillOurs = !current || current === document.body || entry.root.contains(current)
        const target = returnTo?.isConnected ? returnTo : menuButton?.isConnected ? menuButton : null
        if (stillOurs && target && target !== document.body) target.focus?.({ preventScroll: true })
      })
    }
    // initialFocusRef and depth are read once, on opening.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active])

  useEffect(() => {
    if (phase !== 'closing') return undefined
    const timer = setTimeout(() => setPhase((p) => (p === 'closing' ? 'closed' : p)), CLOSE_FALLBACK_MS)
    return () => clearTimeout(timer)
  }, [phase])

  if (phase === 'closed') return null

  function onKeyDown(e) {
    // React bubbles a nested dialog's keys up through this one too (it is rendered
    // inside it); those belong to the nested one.
    if (phase !== 'open' || !rootRef.current?.contains(e.target)) return
    if (e.key === 'Escape') {
      // A menu open inside the dialog takes its Escape first (Dropdown.jsx listens on
      // the document, after this): let the key go on to it.
      if (dialogRef.current?.querySelector('.dropdown-open')) return
      e.stopPropagation()
      onCloseRef.current?.()
    } else if (e.key === 'Tab') {
      const dialog = dialogRef.current
      const items = focusables(dialog)
      if (items.length === 0) {
        e.preventDefault()
        dialog.focus()
        return
      }
      const first = items[0]
      const last = items[items.length - 1]
      const current = document.activeElement
      if (e.shiftKey && (current === first || current === dialog || !dialog.contains(current))) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && (current === last || !dialog.contains(current))) {
        e.preventDefault()
        first.focus()
      }
    }
  }

  return createPortal(
    <div
      ref={rootRef}
      className={`modal-root modal-root-${variant}${phase === 'closing' ? ' modal-closing' : ''}`}
      style={depth > 0 ? { zIndex: `calc(var(--z-modal) + ${depth})` } : undefined}
      onKeyDown={onKeyDown}
    >
      <div
        className="modal-backdrop"
        aria-hidden="true"
        onPointerDown={(e) => {
          pressedOnBackdrop.current = e.target === e.currentTarget
        }}
        onClick={(e) => {
          // Only a press that started here: a text selection dragged out of the dialog
          // and released over the backdrop is not a click on it.
          if (closeOnBackdrop && phase === 'open' && pressedOnBackdrop.current && e.target === e.currentTarget) onCloseRef.current?.()
          pressedOnBackdrop.current = false
        }}
      />
      <div
        ref={dialogRef}
        className={`modal modal-${variant}${className ? ` ${className}` : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={labelledBy ? undefined : label}
        aria-labelledby={labelledBy}
        tabIndex={-1}
        onAnimationEnd={(e) => {
          if (e.target === e.currentTarget && phase === 'closing') setPhase('closed')
        }}
      >
        <Depth.Provider value={depth + 1}>{open ? children : shown.current}</Depth.Provider>
      </div>
    </div>,
    document.body,
  )
}

/** A dialog's title row: the title (give it the `id` the Modal's labelledBy names) and a
 *  close button; `children` go between them (a count, a Reset link). */
export function ModalHeader({ title, id, onClose, closeLabel = 'Close', children }) {
  return (
    <header className="modal-head">
      <h2 className="modal-title" id={id}>
        {title}
      </h2>
      {children}
      {onClose && (
        <button type="button" className="modal-close" aria-label={closeLabel} title={closeLabel} onClick={onClose}>
          <CloseIcon size={16} />
        </button>
      )}
    </header>
  )
}
