// Which of the user's friends are going to an event: their avatars, overlapping, and a
// line of text ("@maya and 2 friends going", format.js friendsGoingText). Friends see each
// other's going RSVPs only; a Maybe stays private, so it never shows here. Renders
// nothing when no friend is going.
//
//   <FriendsGoing event={event} />           the panel, a pick: avatars and the sentence
//   <FriendsGoing event={event} compact />   a tile, a row: smaller, "2 friends going"
//
// The ring around each avatar is the color behind it (--avatar-ring, the page by
// default), so the overlap reads as a cut-out; a card on another color sets it.
import Avatar from './Avatar.jsx'
import { friendsGoingText } from '../format.js'

export default function FriendsGoing({ event, friends = event?.friends_going, compact = false, max = 3, className = '' }) {
  const list = (friends ?? []).filter((friend) => friend?.username)
  if (list.length === 0) return null
  const sentence = friendsGoingText(list)
  // Compact: the names are in the avatars' tooltips and in the title; the words count.
  const text = compact && list.length > 1 ? `${list.length} friends going` : sentence
  const shown = list.slice(0, max)
  const more = list.length - shown.length
  const size = compact ? 20 : 26

  return (
    <span className={`friends-going${compact ? ' friends-going-compact' : ''}${className ? ` ${className}` : ''}`} title={sentence}>
      <span className="friends-going-stack" aria-hidden="true">
        {shown.map((friend) => (
          <Avatar key={friend.id ?? friend.username} username={friend.username} size={size} />
        ))}
        {more > 0 && (
          <span className="avatar avatar-more" style={{ '--avatar-size': `${size}px` }}>
            +{more}
          </span>
        )}
      </span>
      {/* A screen reader hears the whole sentence, with the names, once. */}
      <span className="friends-going-text" aria-hidden={text !== sentence || undefined}>
        {text}
      </span>
      {text !== sentence && <span className="sr-only">{sentence}</span>}
    </span>
  )
}
