// The rules behind /profile's Notifications card (components/NotificationSettings.jsx):
// the daily email and WhatsApp (GET/PUT /me/notifications, POST /me/whatsapp/link).
// Pure functions, so they are tested without a page (notify.test.js).

/** How often the card asks whether the phone has been linked while a code is showing. */
export const LINK_POLL_MS = 3000

/** Which WhatsApp state the card shows: not offered here, offered, or linked. */
export function whatsappState(settings) {
  const wa = settings?.whatsapp
  if (!wa?.available && !wa?.linked) return 'unavailable'
  return wa.linked ? 'linked' : 'unlinked'
}

/** Whole seconds until a link code expires (never below 0). */
export function secondsLeft(expiresAt, now = Date.now()) {
  const end = Date.parse(expiresAt)
  if (Number.isNaN(end)) return 0
  return Math.max(0, Math.ceil((end - now) / 1000))
}

/** "9:41", "0:05". */
export function countdown(seconds) {
  const s = Math.max(0, Math.floor(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** The chat with the bot, for "Open chat": https://wa.me/<digits>, or null. */
export function chatLink(businessNumber) {
  const digits = String(businessNumber ?? '').replace(/\D/g, '')
  return digits ? `https://wa.me/${digits}` : null
}

/** "+1 555 000 1111" for a North American number, else the number as it came. */
export function prettyNumber(businessNumber) {
  const digits = String(businessNumber ?? '').replace(/\D/g, '')
  if (digits.length === 11 && digits.startsWith('1')) {
    return `+1 ${digits.slice(1, 4)} ${digits.slice(4, 7)} ${digits.slice(7)}`
  }
  return businessNumber ? String(businessNumber) : ''
}

/** The settings with one change applied, for an optimistic switch. */
export function withChange(settings, changes) {
  if (!settings) return settings
  const next = { ...settings, whatsapp: { ...settings.whatsapp } }
  if ('email_digest' in changes) next.email_digest = changes.email_digest
  if ('whatsapp_reminders' in changes) next.whatsapp.reminders = changes.whatsapp_reminders
  return next
}
