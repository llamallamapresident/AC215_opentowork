// A crimson pill at the bottom center of the list that glides the page back to the top:
// "Back to today" in the By date view, where the top is today, "Back to top" otherwise.
// It rises in once the page is scrolled more than most of a screen down, and out again
// near the top. It is always mounted so it can animate both ways (styles.css .to-top).
// (It was a small grey circle in the corner at first, which people did not notice.)
import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { ArrowUpIcon } from './icons.jsx'

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

export default function BackToTop() {
  const [shown, setShown] = useState(false)
  const byDate = new URLSearchParams(useLocation().search).get('sort') === 'date'
  const label = byDate ? 'Back to today' : 'Back to top'

  useEffect(() => {
    let frame = 0
    const check = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => setShown(window.scrollY > window.innerHeight * 0.8))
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

  return (
    <button
      type="button"
      className={`to-top${shown ? ' to-top-shown' : ''}`}
      tabIndex={shown ? 0 : -1}
      aria-hidden={!shown}
      onClick={() => window.scrollTo({ top: 0, behavior: reduceMotion() ? 'auto' : 'smooth' })}
    >
      <ArrowUpIcon size={16} />
      {label}
    </button>
  )
}
