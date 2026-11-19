// A person's round mark: their initials (format.js userInitials, "AD" for alice_demo) on
// a color picked from their username, so the same friend is the same color on every
// page. White initials on each color measure 5.7:1 or more, in both themes.
//
//   <Avatar username="alice_demo" />              decorative: the name is written beside it
//   <Avatar username="alice_demo" label />        stands alone: announced as the username
//
// One rule everywhere: the same person shows the same initials in a stack, a list and
// the Settings menu (a stack's overlap stops short of the second letter, styles.css).
import { hashSeed } from '../art.js'
import { userInitials } from '../format.js'

const COLORS = ['#a51c30', '#2f5f9e', '#1f7350', '#6f43a6', '#1b6f73', '#9a4f12', '#8e2a6b', '#4d5562']

/** The avatar color for a username: stable, and spread over the palette. */
export function avatarColor(username) {
  return COLORS[hashSeed(String(username ?? '').toLowerCase()) % COLORS.length]
}

export default function Avatar({ username, size = 32, label = false, className = '' }) {
  return (
    <span
      className={`avatar${className ? ` ${className}` : ''}`}
      style={{ '--avatar-size': `${size}px`, background: avatarColor(username) }}
      title={label ? undefined : username}
      {...(label ? { role: 'img', 'aria-label': username } : { 'aria-hidden': true })}
    >
      {userInitials(username)}
    </span>
  )
}
