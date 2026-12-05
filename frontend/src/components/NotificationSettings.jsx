// /profile's Notifications card (id "notifications", where the daily email's "Email
// settings" link lands): the daily email, off until turned on, and WhatsApp, the assistant
// as a chat plus a reminder before events the user is going to. Rules in src/notify.js.
//
//   GET /me/notifications            what is on, and whether WhatsApp is offered or linked
//   PUT /me/notifications            a switch: optimistic, put back if the save fails
//   POST /me/whatsapp/link           a code; the user sends "LINK <code>" from their phone,
//                                    and the card polls GET until the phone shows as linked
//   DELETE /me/whatsapp              Disconnect, after a confirmation
import { useCallback, useEffect, useRef, useState } from 'react'
import api from '../api.js'
import { friendlyError } from '../profile.js'
import { LINK_POLL_MS, chatLink, countdown, prettyNumber, secondsLeft, whatsappState, withChange } from '../notify.js'
import { ChatIcon, CheckIcon, ClockIcon, ExternalLinkIcon, MailIcon } from './icons.jsx'

/** A labelled on/off switch: a real checkbox, drawn as a track and a knob. */
function Switch({ id, checked, disabled, onChange, labelledBy, describedBy }) {
  return (
    <span className="prof-switch">
      <input
        id={id}
        type="checkbox"
        role="switch"
        checked={checked}
        disabled={disabled}
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="prof-switch-track" aria-hidden="true">
        <span className="prof-switch-knob" />
      </span>
    </span>
  )
}

/** One setting: an icon, a title and a line of explanation, and its control at the end. */
function SettingRow({ id, icon, title, children, control }) {
  return (
    <div className="prof-notify-row">
      <span className="prof-notify-icon" aria-hidden="true">
        {icon}
      </span>
      <div className="prof-notify-text">
        <p id={`${id}-title`} className="prof-notify-title">
          {title}
        </p>
        <div id={`${id}-desc`} className="prof-notify-desc">
          {children}
        </div>
      </div>
      {control && <div className="prof-notify-control">{control}</div>}
    </div>
  )
}

/** While a code is showing: open WhatsApp with the message typed in, or copy it by hand. */
function LinkSteps({ link, onCancel, onRenew }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const left = secondsLeft(link.expires_at, now)
  const expired = left === 0
  return (
    <div className="prof-link" role="group" aria-label="Connect WhatsApp">
      <ol className="prof-link-steps">
        <li>
          Open WhatsApp on your phone with the button, or message <strong>{prettyNumber(link.business_number)}</strong>.
        </li>
        <li>
          Send this message as it is: <code className="prof-link-code">LINK {link.code}</code>
        </li>
      </ol>
      <div className="prof-link-actions">
        {expired ? (
          <button type="button" className="btn btn-primary" onClick={onRenew}>
            Get a new code
          </button>
        ) : (
          <a className="btn btn-primary" href={link.link} target="_blank" rel="noreferrer">
            Open WhatsApp <ExternalLinkIcon size={14} />
          </a>
        )}
        <button type="button" className="btn btn-ghost" onClick={onCancel}>
          Cancel
        </button>
      </div>
      <p className="prof-note prof-link-wait" role="status" aria-live="polite">
        {expired ? 'That code expired.' : `Waiting for your message… The code works for ${countdown(left)} more.`}
      </p>
    </div>
  )
}

export default function NotificationSettings() {
  const [settings, setSettings] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [link, setLink] = useState(null) // the code being waited on, while linking
  const [confirmUnlink, setConfirmUnlink] = useState(false)
  const card = useRef(null)

  const load = useCallback(() => {
    setLoadError(null)
    return api.getNotifications().then(setSettings, (err) => setLoadError(friendlyError(err, 'load your notifications')))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  // The email's "Email settings" link lands on /profile#notifications: show the card once it is there.
  useEffect(() => {
    if (settings && window.location.hash === '#notifications') {
      card.current?.scrollIntoView({ block: 'start' })
    }
  }, [settings])

  // Waiting for the phone's message: ask again every few seconds until it shows as linked.
  useEffect(() => {
    if (!link) return undefined
    const timer = setInterval(() => {
      api.getNotifications().then(
        (next) => {
          setSettings(next)
          if (next.whatsapp?.linked) setLink(null)
        },
        () => {}, // a missed poll is not worth a message; the next one tries again
      )
    }, LINK_POLL_MS)
    return () => clearInterval(timer)
  }, [link])

  async function change(changes) {
    const before = settings
    setError(null)
    setSettings(withChange(settings, changes))
    try {
      setSettings(await api.putNotifications(changes))
    } catch (err) {
      setSettings(before)
      setError(friendlyError(err, 'save that'))
    }
  }

  async function startLink() {
    setError(null)
    setBusy(true)
    try {
      setLink(await api.makeWhatsAppLink())
    } catch (err) {
      setError(err?.status === 503 ? "WhatsApp isn't set up on this Yardbird yet." : friendlyError(err, 'start linking'))
    } finally {
      setBusy(false)
    }
  }

  async function unlink() {
    setError(null)
    setBusy(true)
    try {
      await api.unlinkWhatsApp()
      setConfirmUnlink(false)
      await load()
    } catch (err) {
      setError(friendlyError(err, 'disconnect WhatsApp'))
    } finally {
      setBusy(false)
    }
  }

  const state = whatsappState(settings)
  const chat = chatLink(settings?.whatsapp?.business_number)

  return (
    <section id="notifications" ref={card} className="prof-card-section prof-notify" aria-labelledby="notify-title">
      <h2 id="notify-title" className="prof-section-title">
        Notifications
      </h2>
      <p className="prof-note">Yardbird only messages you about events, and only what you turn on here.</p>

      {!settings && !loadError && (
        <div className="prof-notify-rows" aria-busy="true" aria-label="Loading your notifications">
          <span className="prof-skel prof-skel-row" />
          <span className="prof-skel prof-skel-row" />
        </div>
      )}
      {loadError && (
        <div className="prof-empty" role="alert">
          <p>{loadError}</p>
          <button type="button" className="btn" onClick={load}>
            Try again
          </button>
        </div>
      )}

      {settings && (
        <div className="prof-notify-rows">
          <SettingRow
            id="notify-email"
            icon={<MailIcon size={20} />}
            title="Daily email"
            control={
              <Switch
                id="notify-email-switch"
                checked={settings.email_digest}
                labelledBy="notify-email-title"
                describedBy="notify-email-desc"
                onChange={(on) => change({ email_digest: on })}
              />
            }
          >
            Up to five picks for you and the events you're going to that week, every morning at 7:30. To{' '}
            <span className="prof-email">{settings.email}</span>.
          </SettingRow>

          {state === 'unavailable' && (
            <SettingRow id="notify-wa" icon={<ChatIcon size={20} />} title="WhatsApp">
              Chat with Yardbird's assistant and get reminders on WhatsApp. Not set up on this Yardbird yet.
            </SettingRow>
          )}

          {state === 'unlinked' && (
            <SettingRow
              id="notify-wa"
              icon={<ChatIcon size={20} />}
              title="WhatsApp"
              control={
                !link && (
                  <button type="button" className="btn" onClick={startLink} disabled={busy}>
                    {busy ? 'Starting…' : 'Connect'}
                  </button>
                )
              }
            >
              Ask Yardbird's assistant what's on from WhatsApp, and get a reminder before events you're going to.
              Messages pass through WhatsApp, which Meta runs.
              {link && <LinkSteps link={link} onCancel={() => setLink(null)} onRenew={startLink} />}
            </SettingRow>
          )}

          {state === 'linked' && (
            <>
              <SettingRow
                id="notify-wa"
                icon={<ChatIcon size={20} />}
                title={
                  <>
                    WhatsApp{' '}
                    <span className="prof-notify-badge" role="status">
                      <CheckIcon size={12} /> Connected
                    </span>
                  </>
                }
                control={
                  chat && (
                    <a className="btn" href={chat} target="_blank" rel="noreferrer">
                      Open chat <ExternalLinkIcon size={14} />
                    </a>
                  )
                }
              >
                Your phone ending {settings.whatsapp.number?.replace(/\D/g, '')}. Ask things like "free food today" or
                "what are my friends going to?"
              </SettingRow>
              <SettingRow
                id="notify-remind"
                icon={<ClockIcon size={20} />}
                title="Event reminders"
                control={
                  <Switch
                    id="notify-remind-switch"
                    checked={settings.whatsapp.reminders}
                    labelledBy="notify-remind-title"
                    describedBy="notify-remind-desc"
                    onChange={(on) => change({ whatsapp_reminders: on })}
                  />
                }
              >
                A WhatsApp message two hours before each event you said I'll go to (the evening before for morning
                events).
              </SettingRow>
              <div className="prof-notify-unlink">
                {confirmUnlink ? (
                  <>
                    <span className="prof-note">Disconnect WhatsApp? Reminders and chat stop.</span>
                    <button type="button" className="btn" onClick={unlink} disabled={busy}>
                      {busy ? 'Disconnecting…' : 'Disconnect'}
                    </button>
                    <button type="button" className="btn btn-ghost" onClick={() => setConfirmUnlink(false)}>
                      Keep it
                    </button>
                  </>
                ) : (
                  <button type="button" className="btn btn-ghost prof-notify-unlink-btn" onClick={() => setConfirmUnlink(true)}>
                    Disconnect WhatsApp
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      )}
      {error && (
        <p className="form-error prof-notify-error" role="alert">
          {error}
        </p>
      )}
    </section>
  )
}
