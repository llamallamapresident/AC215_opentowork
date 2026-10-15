// Small inline SVG icons. They draw in currentColor, so CSS sets their color, and are
// hidden from screen readers: the button or badge around each one carries the label.
const base = {
  width: 16,
  height: 16,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 2.2,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
}

/** I'm interested. `filled` once the user has said so. */
export function HeartIcon({ filled = false, size = 16 }) {
  return (
    <svg {...base} width={size} height={size} fill={filled ? 'currentColor' : 'none'}>
      <path d="M12 20.5s-7.5-4.6-9.2-9.4C1.7 7.9 3.8 4.5 7.2 4.5c2 0 3.6 1.1 4.8 2.8 1.2-1.7 2.8-2.8 4.8-2.8 3.4 0 5.5 3.4 4.4 6.6-1.7 4.8-9.2 9.4-9.2 9.4z" />
    </svg>
  )
}

/** Must go. */
export function CheckIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size} strokeWidth={3}>
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  )
}

/** Might go: a star, "keep an eye on this one". */
export function StarIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size} fill="currentColor" strokeWidth={1.5}>
      <path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.8l-5.2 2.8 1-5.8-4.3-4.1 5.9-.8z" />
    </svg>
  )
}

export function ChevronIcon({ size = 14 }) {
  return (
    <svg {...base} width={size} height={size} className="chevron">
      <path d="M6 9l6 6 6-6" />
    </svg>
  )
}

export function SearchIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="11" cy="11" r="6.5" />
      <path d="M20 20l-4.2-4.2" />
    </svg>
  )
}

export function CloseIcon({ size = 14 }) {
  return (
    <svg {...base} width={size} height={size} strokeWidth={2.6}>
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  )
}

/** Multi-day events: a calendar page with a span across it. */
export function SpanIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <rect x="3.5" y="5" width="17" height="15" rx="2.5" />
      <path d="M3.5 10h17M8 3v4M16 3v4M7.5 15h9" />
    </svg>
  )
}

export function TagIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M3.5 12.6V4.5a1 1 0 0 1 1-1h8.1l8 8a1.5 1.5 0 0 1 0 2.1l-6.9 6.9a1.5 1.5 0 0 1-2.1 0z" />
      <circle cx="8.5" cy="8.5" r="1.4" fill="currentColor" />
    </svg>
  )
}

/** Type: four squares, the main kinds of event. */
export function TypeIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <rect x="4" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" />
    </svg>
  )
}

/** Hide: an eye, struck through. */
export function EyeOffIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12s-3.5 6.5-9.5 6.5S2.5 12 2.5 12z" />
      <circle cx="12" cy="12" r="2.8" />
      <path d="M4 20L20 4" />
    </svg>
  )
}
