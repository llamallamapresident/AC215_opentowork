// A button that opens a small menu under it: the multi-day lists and the tag filter.
// The menu eases in on open and out on close (styles.css .dropdown-menu). A click
// anywhere outside it or Escape closes it; Escape stops there, so it does not also close
// the event panel.
//
// `children` is the menu's content, or a function given `close` for items that should
// close the menu when chosen.
import { useEffect, useRef, useState } from 'react'

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

export default function Dropdown({ label, ariaLabel, buttonClassName = 'btn btn-small', align = 'left', menuClassName = '', children }) {
  // closed -> open -> closing (playing the exit animation) -> closed
  const [state, setState] = useState('closed')
  const ref = useRef(null)

  const close = () => setState((s) => (s === 'open' ? (reduceMotion() ? 'closed' : 'closing') : s))
  const toggle = () => (state === 'open' ? close() : setState('open'))

  useEffect(() => {
    if (state !== 'open') return undefined
    const onPointer = (e) => ref.current && !ref.current.contains(e.target) && close()
    document.addEventListener('pointerdown', onPointer)
    return () => document.removeEventListener('pointerdown', onPointer)
  }, [state])

  function onKeyDown(e) {
    if (e.key === 'Escape' && state === 'open') {
      e.stopPropagation() // the panel listens for Escape on window
      close()
      ref.current?.querySelector('.dropdown-button')?.focus()
    }
  }

  return (
    <div ref={ref} className={`dropdown${state === 'open' ? ' dropdown-open' : ''}`} onKeyDown={onKeyDown}>
      <button
        type="button"
        className={`${buttonClassName} dropdown-button`}
        aria-expanded={state === 'open'}
        aria-haspopup="true"
        aria-label={ariaLabel}
        onClick={toggle}
      >
        {label}
      </button>
      {state !== 'closed' && (
        <div
          className={`dropdown-menu dropdown-${align} ${menuClassName}${state === 'closing' ? ' dropdown-closing' : ''}`}
          onAnimationEnd={(e) => e.target === e.currentTarget && state === 'closing' && setState('closed')}
        >
          {typeof children === 'function' ? children(close) : children}
        </div>
      )}
    </div>
  )
}
