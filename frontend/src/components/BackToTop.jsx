// A pill at the bottom of the page that glides it back to the top: "Back to today" on
// Catalog's date-sorted list, where the top is today, "Back to top" elsewhere. Not on
// Discover or Chat, whose deck and transcript scroll inside themselves, nor on Catalog's
// map, which never scrolls the page (shell.js backToTopMode). It rises in once the page
// is scrolled more than most of a screen down, and out again near the top. It stays
// mounted so it can animate both ways (styles.css .to-top).
//
// Wide screens: a crimson pill. Where the page leaves a margin wide enough (1320px and
// up) it sits in the right margin, clear of every tile, and shows whenever the page is
// scrolled down; beside Catalog's event panel it is centered over the list, which is one
// column of tiles then, so it covers the middle of a tile and never its buttons; anywhere
// else (a narrower window) it is centered and shows only while the user scrolls back up,
// so it never rests on a tile's I'll go. Phones: a round button at the bottom right above
// the tab bar, its words for screen readers only (styles/shell.css .shell-totop), also
// only while scrolling back up: scrolling down to read, it would sit on the content under
// the thumb. While Profile's save bar is up it stays hidden (styles/shell.css).
// (It was a small grey circle in the corner at first, which people did not notice on
// wide screens; on phones the moment it shows, scrolling up, is when it is wanted.)
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { PHONE_QUERY, backToTopMode } from '../shell.js'
import { ArrowUpIcon } from './icons.jsx'
import '../styles/shell.css'

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
const onPhone = () => window.matchMedia?.(PHONE_QUERY).matches ?? false
// Where the pill can stay up without covering anything: a margin beside the page, or the
// one-column list beside Catalog's panel (styles.css .split-open).
const ROOMY_QUERY = '(min-width: 1320px)'
const roomy = () => !onPhone() && ((window.matchMedia?.(ROOMY_QUERY).matches ?? false) || Boolean(document.querySelector('.split-open')))

// Pixels of travel before a change of scroll direction counts (a finger's jitter is not one).
const TURN = 6

export default function BackToTop() {
  const [shown, setShown] = useState(false)
  const { pathname, search } = useLocation()
  const mode = backToTopMode(pathname, search)

  useEffect(() => {
    let frame = 0
    let lastY = window.scrollY
    let goingUp = false
    const check = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const y = window.scrollY
        if (y < lastY - TURN) goingUp = true
        else if (y > lastY + TURN) goingUp = false
        if (Math.abs(y - lastY) > TURN) lastY = y
        const far = y > window.innerHeight * 0.8
        setShown(far && (goingUp || roomy()))
      })
    }
    check()
    window.addEventListener('scroll', check, { passive: true })
    window.addEventListener('resize', check)
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('scroll', check)
      window.removeEventListener('resize', check)
    }
  }, [])

  if (mode === null) return null
  const label = mode === 'today' ? 'Back to today' : 'Back to top'
  return (
    <button
      type="button"
      className={`to-top shell-totop${shown ? ' to-top-shown' : ''}`}
      tabIndex={shown ? 0 : -1}
      aria-hidden={!shown}
      title={label}
      onClick={() => window.scrollTo({ top: 0, behavior: reduceMotion() ? 'auto' : 'smooth' })}
    >
      <ArrowUpIcon size={16} />
      <span className="shell-totop-label">{label}</span>
    </button>
  )
}
