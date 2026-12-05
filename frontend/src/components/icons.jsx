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

/** The ♥ Interested heart. `filled` once the user has said so. */
export function HeartIcon({ filled = false, size = 16 }) {
  return (
    <svg {...base} width={size} height={size} fill={filled ? 'currentColor' : 'none'}>
      <path d="M12 20.5s-7.5-4.6-9.2-9.4C1.7 7.9 3.8 4.5 7.2 4.5c2 0 3.6 1.1 4.8 2.8 1.2-1.7 2.8-2.8 4.8-2.8 3.4 0 5.5 3.4 4.4 6.6-1.7 4.8-9.2 9.4-9.2 9.4z" />
    </svg>
  )
}

/** Going (I'll go), and a check wherever one is needed. */
export function CheckIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size} strokeWidth={3}>
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  )
}

/** Maybe: a star, "keep an eye on this one". */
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

// --- Calendar apps, for the panel's Add to calendar buttons --------------------------
// Simple marks in each app's colors, drawn here rather than copied logos.

/** Google Calendar: a calendar page with Google's four colors and "31". */
export function GoogleCalendarIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect x="3" y="3" width="18" height="18" rx="3" fill="#fff" />
      <path d="M3 6a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v2H3z" fill="#4285F4" />
      <path d="M17 21h1a3 3 0 0 0 3-3v-1h-4z" fill="#EA4335" />
      <path d="M3 17v1a3 3 0 0 0 3 3h1v-4z" fill="#34A853" />
      <path d="M21 8v9h-4V8z" fill="#FBBC04" />
      <text x="10" y="17.2" textAnchor="middle" fontSize="8.5" fontWeight="700" fill="#4285F4" fontFamily="system-ui, sans-serif">
        31
      </text>
    </svg>
  )
}

/** Outlook: the blue tile with an O. */
export function OutlookIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <rect x="8" y="4" width="13" height="16" rx="2" fill="#28A8EA" />
      <path d="M8 9h13v7l-6.5 4H8z" fill="#0078D4" opacity="0.55" />
      <rect x="2.5" y="6.5" width="11" height="11" rx="2" fill="#0F6CBD" />
      <ellipse cx="8" cy="12" rx="2.6" ry="3.2" fill="none" stroke="#fff" strokeWidth="1.8" />
    </svg>
  )
}

/** Apple Calendar: an apple. */
export function AppleIcon({ size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
      <path d="M12.2 7.4c1.1-.1 2.3-.8 3.4-.8 1.6 0 3 .9 3.8 2.2-2.9 1.6-2.5 5.9.6 7-.6 1.7-1.6 3.4-2.7 4.4-.8.7-1.7.8-2.6.4-.9-.4-1.6-.5-2.5-.5s-1.6.1-2.5.5c-.9.4-1.8.3-2.6-.4C5 18.4 3.6 15 3.9 11.9c.2-2.6 1.9-4.6 4.2-4.7 1.3 0 2.6.9 4.1.2z" />
      <path d="M12.3 6.2c-.1-1.8 1.3-3.5 3.2-3.7.2 1.9-1.4 3.6-3.2 3.7z" />
    </svg>
  )
}

/** Jump to day: a calendar page with one day marked. */
export function CalendarIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <rect x="3.5" y="5" width="17" height="15" rx="2.5" />
      <path d="M3.5 10h17M8 3v4M16 3v4" />
      <rect x="13" y="13.5" width="3.5" height="3.5" rx="0.8" fill="currentColor" stroke="none" />
    </svg>
  )
}

/** Not for me, on every surface: the ✕ of the deck's button (a swipe left), its toast and
 *  its undo mark, so the choice looks the same wherever it is made. The same mark as
 *  CloseIcon; a separate name so a decision never borrows "close" by accident. */
export function NotForMeIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size} strokeWidth={2.6}>
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  )
}

/** A thumb down. Not for me used it once; that is NotForMeIcon (the ✕) now everywhere. */
export function ThumbDownIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M17 3.5h2.5a1.5 1.5 0 0 1 1.5 1.5v7a1.5 1.5 0 0 1-1.5 1.5H17z" />
      <path d="M17 13.5l-3.6 6.3a1.9 1.9 0 0 1-3.4-1.6l.9-3.7H5.3a2 2 0 0 1-2-2.4l1.3-6.3A2.3 2.3 0 0 1 6.9 3.5H17" />
    </svg>
  )
}

/** Back to top. */
export function ArrowUpIcon({ size = 18 }) {
  return (
    <svg {...base} width={size} height={size} strokeWidth={2.4}>
      <path d="M12 19V5M5.5 11.5L12 5l6.5 6.5" />
    </svg>
  )
}

/** The next card in the deck. */
export function ArrowDownIcon({ size = 18 }) {
  return (
    <svg {...base} width={size} height={size} strokeWidth={2.4}>
      <path d="M12 5v14M5.5 12.5L12 19l6.5-6.5" />
    </svg>
  )
}

/** The event's details: the info mark people already read as "more about this". */
export function InfoIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5.5" />
      <circle cx="12" cy="7.6" r="0.7" fill="currentColor" stroke="none" />
    </svg>
  )
}

/** Why a card is recommended: a small four-point sparkle. */
export function SparkleIcon({ size = 14 }) {
  return (
    <svg {...base} width={size} height={size} fill="currentColor" stroke="none">
      <path d="M12 2.5l2.1 6.4 6.4 2.1-6.4 2.1L12 19.5l-2.1-6.4L3.5 11l6.4-2.1z" />
    </svg>
  )
}

/** Back, this way. */
export function ChevronLeftIcon({ size = 14 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M14.5 6l-6 6 6 6" />
    </svg>
  )
}

/** More, this way. */
export function ChevronRightIcon({ size = 14 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M9.5 6l6 6-6 6" />
    </svg>
  )
}

/** Open the event's own page. */
export function ExternalLinkIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M14 4h6v6M20 4l-9 9" />
      <path d="M19 13.5V18a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h4.5" />
    </svg>
  )
}

/** Take a swipe back. */
export function UndoIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M8.5 5L4 9.5 8.5 14" />
      <path d="M4 9.5h10a6 6 0 0 1 0 12h-3" />
    </svg>
  )
}

/** The Discover deck: a small bird on the wing. */
export function BirdIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size} strokeWidth={1.8}>
      <path d="M21 7.5c-1 .4-2 .5-3 .4A4.2 4.2 0 0 0 10.6 10L4 16.8c2.8 1.5 6.3 1.6 9.2.1l1.4-.8a9.5 9.5 0 0 0 4.6-5.6l1.8-2.6z" />
      <path d="M10.6 10l2.3 2.2M3 20.5l3-3" />
      <circle cx="16.4" cy="8.6" r="0.4" fill="currentColor" stroke="none" />
    </svg>
  )
}

/** The settings menu. */
export function GearIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2.5v2.4M12 19.1v2.4M2.5 12h2.4M19.1 12h2.4M5.3 5.3l1.7 1.7M17 17l1.7 1.7M5.3 18.7L7 17M17 7l1.7-1.7" />
      <circle cx="12" cy="12" r="7" />
    </svg>
  )
}

/** Light mode. */
export function SunIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8" />
    </svg>
  )
}

/** Dark mode. */
export function MoonIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7z" />
    </svg>
  )
}

/** The profile. */
export function UserIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="12" cy="8" r="4" />
      <path d="M4.5 21a7.5 7.5 0 0 1 15 0" />
    </svg>
  )
}

/** Sign out. */
export function LogOutIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M9.5 21H5.5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
      <path d="M16 17l5-5-5-5M21 12H9.5" />
    </svg>
  )
}

// --- The five destinations, and the controls around them ----------------------------

/** Discover: a compass, "find your way to something new". */
export function CompassIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="12" cy="12" r="9" />
      <path d="M15.6 8.4l-2.2 5-5 2.2 2.2-5z" />
    </svg>
  )
}

/** Catalog: the browsing grid. */
export function GridIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.8" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.8" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.8" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.8" />
    </svg>
  )
}

/** A list view: three rows. */
export function ListIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M9 6.5h11M9 12h11M9 17.5h11" />
      <circle cx="4.75" cy="6.5" r="1.15" fill="currentColor" stroke="none" />
      <circle cx="4.75" cy="12" r="1.15" fill="currentColor" stroke="none" />
      <circle cx="4.75" cy="17.5" r="1.15" fill="currentColor" stroke="none" />
    </svg>
  )
}

/** A map view: a folded map. */
export function MapIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M9 4.5L3.5 6.6v12.9L9 17.4l6 2.1 5.5-2.1V4.5L15 6.6z" />
      <path d="M9 4.5v12.9M15 6.6v12.9" />
    </svg>
  )
}

/** Social, and how many people are going: two people. */
export function PeopleIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M16.5 20.5v-1.8a3.7 3.7 0 0 0-3.7-3.7H6.2a3.7 3.7 0 0 0-3.7 3.7v1.8" />
      <circle cx="9.5" cy="7.5" r="3.7" />
      <path d="M21.5 20.5v-1.8a3.7 3.7 0 0 0-2.8-3.6M15.8 3.9a3.7 3.7 0 0 1 0 7.2" />
    </svg>
  )
}

/** Chat: a speech bubble. */
export function ChatIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M20.5 11.6c0 4.4-3.8 7.9-8.5 7.9-1.2 0-2.4-.2-3.4-.6L3.5 20.5l1.4-3.9a7.6 7.6 0 0 1-1.4-5c0-4.4 3.8-7.9 8.5-7.9s8.5 3.5 8.5 7.9z" />
    </svg>
  )
}

/** Saved: a bookmark, "kept for later". `filled` for a mark that says it is kept. */
export function BookmarkIcon({ filled = false, size = 16 }) {
  return (
    <svg {...base} width={size} height={size} fill={filled ? 'currentColor' : 'none'}>
      <path d="M7 3.5h10a1.5 1.5 0 0 1 1.5 1.5v15.5L12 16.4l-6.5 4.1V5A1.5 1.5 0 0 1 7 3.5z" />
    </svg>
  )
}

/** Send a message: a paper plane. */
export function SendIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M20.5 3.5L10.6 13.4" />
      <path d="M20.5 3.5l-6.3 17-3.6-7.1-7.1-3.6z" />
    </svg>
  )
}

/** Filters: three sliders. */
export function SlidersIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M3.5 6.5h9M17.5 6.5h3M3.5 12h3M10.5 12h10M3.5 17.5h11M18.5 17.5h2" />
      <circle cx="15" cy="6.5" r="2.3" />
      <circle cx="8.5" cy="12" r="2.3" />
      <circle cx="16.5" cy="17.5" r="2.3" />
    </svg>
  )
}

/** A place: the map pin. */
export function PinIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M12 21s7-6.1 7-11a7 7 0 1 0-14 0c0 4.9 7 11 7 11z" />
      <circle cx="12" cy="10" r="2.5" />
    </svg>
  )
}

/** A time: the clock. */
export function ClockIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7.2V12l3.2 2" />
    </svg>
  )
}

/** Back to the defaults: an arrow turning back on itself. */
export function ResetIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M3.5 4.5v5h5" />
      <path d="M4.4 15a8.5 8.5 0 1 0 1.8-8.6L3.5 9.5" />
    </svg>
  )
}

/** More actions: three dots in a row. */
export function DotsIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <circle cx="5.5" cy="12" r="1.7" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.7" fill="currentColor" stroke="none" />
      <circle cx="18.5" cy="12" r="1.7" fill="currentColor" stroke="none" />
    </svg>
  )
}

/** Copy: two sheets, one over the other. */
export function CopyIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <rect x="8.5" y="8.5" width="12" height="12" rx="2.5" />
      <path d="M15.5 8.5V6A2.5 2.5 0 0 0 13 3.5H6A2.5 2.5 0 0 0 3.5 6v7A2.5 2.5 0 0 0 6 15.5h2.5" />
    </svg>
  )
}

/** Add. */
export function PlusIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M12 5v14M5 12h14" />
    </svg>
  )
}

/** Go on: an arrow to the right. */
export function ArrowRightIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M4.5 12h15M13 5.5l6.5 6.5-6.5 6.5" />
    </svg>
  )
}

/** A top pick, what is hot: a flame. */
export function FlameIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M12 21.5c-4 0-7-2.8-7-6.6 0-2.9 1.7-4.9 3.4-6.5.2 1.7 1 2.9 2.2 3.4-.3-3.8 1.3-6.8 4.4-9.3.3 3 1.6 4.9 3.1 6.6 1.2 1.4 1.9 3.1 1.9 5.3 0 4.1-3.1 7.1-8 7.1z" />
      <path d="M12 21.5c-1.7 0-2.9-1.2-2.9-2.8 0-1.6 1-2.6 2-3.5.3 1 .9 1.6 1.6 1.8 0-1.4.6-2.5 1.6-3.4.4 1.5 1.7 2.5 1.7 4.6 0 1.9-1.6 3.3-4 3.3z" />
    </svg>
  )
}

/** Email: an envelope (the daily email on /profile). */
export function MailIcon({ size = 16 }) {
  return (
    <svg {...base} width={size} height={size}>
      <path d="M4.5 5.5h15a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2z" />
      <path d="M3 7l9 6.5L21 7" />
    </svg>
  )
}
