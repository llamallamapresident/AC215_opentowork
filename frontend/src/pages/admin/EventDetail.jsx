// /manage/events/:id: one event as the admin sees it, and the place to change it.
//
// Three kinds of change, three calls:
// - The form holds the effective values. Save sends the difference from the scraped
//   values as the whole override set (PUT replaces it), so a field typed back to its
//   scraped value loses its override. Reset drops every override at once (DELETE).
// - Hide / Unhide and Duplicate of are moderation, not edits: PATCH, one key each.
// Every call answers with the event as it now is, and the page redraws from that.
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import api from '../../api.js'
import AdminNav from '../../components/AdminNav.jsx'
import EventFields from './EventFields.jsx'
import EventFlags from './EventFlags.jsx'
import { FIELDS, formFromEvent, overridesFromForm } from './eventFields.js'
import { formatDateLine } from '../../format.js'

const byName = Object.fromEntries(FIELDS.map((f) => [f.name, f]))

/** A scraped value as text, for "Was: ...". */
function show(name, value) {
  if (value === null || value === undefined || value === '') return 'empty'
  if (byName[name].kind === 'datetime') return formatDateLine(value)
  return String(value)
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`
const differ = (n) => (n === 1 ? '1 field differs' : `${n} fields differ`)

export default function AdminEventDetail() {
  const { id } = useParams()
  const [event, setEvent] = useState(null)
  const [form, setForm] = useState(null)
  const [dup, setDup] = useState('') // the "Duplicate of" input
  const [busy, setBusy] = useState(null) // which action is in flight
  const [loadError, setLoadError] = useState(null)
  // Outcome of the last action, shown next to the buttons that caused it: the form's
  // for save and reset, the moderation card's for the rest.
  const [status, setStatus] = useState(null) // { where: 'form' | 'moderation', error?, notice? }

  // Every answer from the backend is the whole event: take it, and refill the form.
  function apply(next) {
    setEvent(next)
    setForm(formFromEvent(next))
    setDup(next.duplicate_of === null ? '' : String(next.duplicate_of))
  }

  useEffect(() => {
    let cancelled = false
    setEvent(null)
    setLoadError(null)
    setStatus(null)
    api
      .adminGetEvent(id)
      .then((e) => !cancelled && apply(e))
      .catch((err) => !cancelled && setLoadError(err.message))
    return () => {
      cancelled = true
    }
  }, [id])

  async function run(key, where, call, notice) {
    setBusy(key)
    setStatus(null)
    try {
      apply(await call())
      setStatus({ where, notice })
    } catch (err) {
      setStatus({ where, error: err.message })
    } finally {
      setBusy(null)
    }
  }

  if (loadError) {
    return (
      <>
        <AdminNav />
        <h1>Event</h1>
        <p className="error">Could not load this event: {loadError}</p>
      </>
    )
  }
  if (!event) {
    return (
      <>
        <AdminNav />
        <p className="muted">Loading…</p>
      </>
    )
  }

  const overridden = Object.keys(event.overrides)
  const pending = overridesFromForm(event, form)
  const pendingCount = Object.keys(pending).length
  const notes = Object.fromEntries(
    overridden.map((name) => [
      name,
      <span className="field-note">
        Edited. Was: <strong>{show(name, event.scraped[name])}</strong>
      </span>,
    ]),
  )
  const moderate = (body, notice) => run('moderate', 'moderation', () => api.adminModerateEvent(event.id, body), notice)
  const statusLine = (where) =>
    status?.where === where && (
      <p className={status.error ? 'form-error' : 'notice'}>{status.error ?? status.notice}</p>
    )

  function save(e) {
    e.preventDefault()
    run(
      'save',
      'form',
      () => api.adminSetOverrides(event.id, pending),
      pendingCount
        ? `Saved. ${differ(pendingCount)} from the scraped values.`
        : 'Saved. Every field matches the scraped values, so there are no overrides.',
    )
  }

  return (
    <>
      <AdminNav />
      <p className="muted small">
        <Link to="/manage">← All events</Link>
      </p>
      <div className="page-head">
        <h1>{event.title}</h1>
        <EventFlags event={event} />
      </div>
      <p className="subtitle">
        #{event.id} · {event.source_id} · {event.external_id}
      </p>

      <div className="admin-columns">
        <form className="card" onSubmit={save}>
          <h2 className="card-title">Fields</h2>
          <p className="muted small">
            What users see. Edits are kept apart from the scraped values, so the next scraping run cannot undo them.
          </p>
          <EventFields values={form} onChange={setForm} edited={overridden} notes={notes} disabled={busy !== null} />
          {statusLine('form')}
          <div className="form-actions">
            <button type="submit" className="btn btn-primary" disabled={busy !== null}>
              {busy === 'save' ? 'Saving…' : 'Save'}
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy !== null || overridden.length === 0}
              onClick={() => run('reset', 'form', () => api.adminClearOverrides(event.id), 'Back to the scraped values.')}
            >
              {busy === 'reset' ? 'Resetting…' : 'Reset to scraped'}
            </button>
            <span className="muted small">{differ(pendingCount)} from the scraped values</span>
          </div>
        </form>

        <aside>
          <section className="card">
            <h2 className="card-title">Moderation</h2>
            <p className="muted small">{event.hidden ? 'Hidden: shown to nobody, in no list.' : 'Visible to users.'}</p>
            <button
              type="button"
              className={`btn btn-small ${event.hidden ? '' : 'btn-danger'}`}
              disabled={busy !== null}
              onClick={() => moderate({ hidden: !event.hidden }, event.hidden ? 'Visible again.' : 'Hidden.')}
            >
              {event.hidden ? 'Unhide' : 'Hide'}
            </button>

            <p className="muted small spaced">
              {event.duplicate_of === null ? (
                'Not marked as a duplicate.'
              ) : (
                <>
                  Duplicate of <Link to={`/manage/events/${event.duplicate_of}`}>#{event.duplicate_of}</Link>: out of
                  the feed, still on the lists of people who had saved it.
                </>
              )}
            </p>
            <div className="form-actions">
              <label htmlFor="dup" className="muted small">
                Duplicate of #
              </label>
              <input id="dup" className="inline-input" type="number" min="1" value={dup} onChange={(e) => setDup(e.target.value)} />
              <button
                type="button"
                className="btn btn-small"
                disabled={busy !== null || !dup}
                onClick={() => moderate({ duplicate_of: Number(dup) }, `Marked as a duplicate of #${dup}.`)}
              >
                Mark
              </button>
              <button
                type="button"
                className="btn btn-small btn-ghost"
                disabled={busy !== null || event.duplicate_of === null}
                onClick={() => moderate({ duplicate_of: null }, 'No longer a duplicate.')}
              >
                Clear
              </button>
            </div>
            {statusLine('moderation')}
          </section>

          <section className="card">
            <h2 className="card-title">Facts</h2>
            <dl className="facts">
              <dt>Id</dt>
              <dd>{event.id}</dd>
              <dt>Source</dt>
              <dd>{event.source_id}</dd>
              <dt>External id</dt>
              <dd>{event.external_id}</dd>
              <dt>Tags</dt>
              <dd>{event.tags.length ? event.tags.join(', ') : 'none'}</dd>
              <dt>Extracted</dt>
              <dd>{formatDateLine(event.extracted_at)}</dd>
              <dt>Confidence</dt>
              <dd>{event.confidence === null ? 'unknown' : event.confidence.toFixed(2)}</dd>
              <dt>Admin change</dt>
              <dd>{event.admin_updated_at ? formatDateLine(event.admin_updated_at) : 'never'}</dd>
              <dt>Reactions</dt>
              <dd>
                {plural(event.stats.likes, 'like')} · {plural(event.stats.dislikes, 'dislike')} ·{' '}
                {plural(event.stats.rsvps, 'RSVP')}
              </dd>
              <dt>Links</dt>
              <dd>
                <a href={event.source_url} target="_blank" rel="noreferrer">
                  Event page
                </a>
                {event.rsvp_url && (
                  <>
                    {' · '}
                    <a href={event.rsvp_url} target="_blank" rel="noreferrer">
                      RSVP page
                    </a>
                  </>
                )}
              </dd>
            </dl>
          </section>
        </aside>
      </div>
    </>
  )
}
