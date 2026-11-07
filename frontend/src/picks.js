// The day's picks as deck cards (pages/Scout.jsx). Each pick's event carries the
// model's one sentence as the card's one reason, in the shape EventCard.reasons already
// has, so the deck's "why" footnote and sheet (pages/Discover.jsx whyHeadline, whyLines)
// show it with no special case. No React, no API.

export const AI_REASON_DETAIL = 'The AI read your profile and the upcoming events and chose this one for you.'

/** POST /me/picks' picks -> EventCards with the reason as their why. */
export function cardsFromPicks(picks) {
  return (picks ?? []).map(({ event, reason }) => ({
    ...event,
    reason: 'ai',
    reasons: [{
      kind: 'ai',
      label: 'Picked for you',
      summary: (reason ?? '').trim() || 'Picked for you',
      detail: AI_REASON_DETAIL,
      weight: null,
      tags: [],
      count: null,
      events: [],
    }],
  }))
}
