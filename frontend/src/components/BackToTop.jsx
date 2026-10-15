// A round button in the bottom right that glides the page back to the top. It fades in
// once the page is scrolled more than a screen down, and out again near the top. It is
// always mounted so it can animate both ways (styles.css .to-top).
import { useEffect, useState } from 'react'
import { ArrowUpIcon } from './icons.jsx'

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

export default function BackToTop() {
  const [shown, setShown] = useState(false)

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
      aria-label="Back to top"
      title="Back to top"
      tabIndex={shown ? 0 : -1}
      aria-hidden={!shown}
      onClick={() => window.scrollTo({ top: 0, behavior: reduceMotion() ? 'auto' : 'smooth' })}
    >
      <ArrowUpIcon />
    </button>
  )
}
