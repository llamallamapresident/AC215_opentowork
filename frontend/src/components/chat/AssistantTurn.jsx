// One answer in the Chat transcript (an assistant entry, chat.js), top to bottom:
//   - the heading of a chip edit ("Without “This weekend”"), and the no-model banner
//   - the assistant's words (its intro, its nothing-fits line, or its polite decline)
//   - the filters it applied as chips, each removable; the ones the search had to drop
//     struck through, with the backend's code-written line that says how many fit
//     (AskResult.note)
//   - the picks, laid out by count (chat.pickLayout): a hero, a row, a grid; or, when the
//     answer is only about events the answer before showed, compact rows (answerLayout),
//     since their full cards are right above
//   - the two More rows: the rest of what each channel found, four at a time ("Closest
//     we found" when nothing fit), titled for the plan (chat.moreTitles: "More coming
//     up" when the student asked to leave their taste out)
//   - follow-up chips, on the latest answer only
// A pending entry is the loading skeleton; a failed one says why and offers a retry.
import { useEffect, useId, useState } from 'react'
import ChatCard from './ChatCard.jsx'
import { BirdIcon, ChevronIcon, CloseIcon, InfoIcon } from '../icons.jsx'
import { MORE_PREVIEW, NO_MODEL_BANNER, answerLayout, answerNote, answerText, loadingText, moreSections, moreTitles, planChips } from '../../chat.js'

// Phones start with the More rows folded, so the picks and the next question stay close.
const PHONE = '(max-width: 600px)'
const onPhone = () => window.matchMedia?.(PHONE).matches ?? false

/** The bird beside every answer. */
function Avatar() {
  return (
    <span className="chat-bird" aria-hidden="true">
      <BirdIcon size={18} />
    </span>
  )
}

/** The answer's filters. A chip the search dropped is struck through and stays put. */
function PlanChips({ plan, disabled, onRemove }) {
  const chips = planChips(plan)
  if (chips.length === 0) return null
  return (
    <ul className="chat-plan" aria-label="Filters this answer used">
      {chips.map((chip) =>
        chip.relaxed ? (
          <li key={chip.key} className="chip chip-sm chat-plan-chip chat-plan-relaxed" title={chip.full ? `Dropped to find more events: ${chip.full}` : 'Dropped to find more events'}>
            <s>{chip.label}</s>
            <span className="sr-only"> (dropped{chip.full ? `: ${chip.full}` : ''})</span>
          </li>
        ) : (
          <li key={chip.key}>
            <button
              type="button"
              className="chip chip-sm chat-plan-chip"
              disabled={disabled}
              onClick={() => onRemove(chip)}
              aria-label={`Remove filter: ${chip.full ?? chip.label}`}
              title={chip.full ? `Search again without ${chip.full}` : 'Search again without this'}
            >
              {chip.label}
              <CloseIcon size={11} />
            </button>
          </li>
        ),
      )}
    </ul>
  )
}

/** A folding row of compact cards: what one channel found beyond the picks. Open, it
 *  shows the first MORE_PREVIEW and a "Show all" for the rest, so an answer stays about
 *  its picks and the next question stays in reach. */
function MoreRow({ title, picks, plan, onOpen, onLocal, startOpen }) {
  const [open, setOpen] = useState(startOpen)
  const [all, setAll] = useState(false)
  const id = useId()
  if (picks.length === 0) return null
  const hidden = all ? 0 : Math.max(0, picks.length - MORE_PREVIEW)
  const shown = hidden ? picks.slice(0, MORE_PREVIEW) : picks
  return (
    <section className={`chat-more${open ? ' chat-more-open' : ''}`}>
      <h4 className="chat-more-head">
        <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}>
          <span>
            {title} <span className="chat-more-count">({picks.length})</span>
          </span>
          <ChevronIcon size={14} />
        </button>
      </h4>
      {open && (
        <div id={id}>
          <ul className="chat-more-list">
            {shown.map((pick) => (
              <ChatCard key={pick.event.id} pick={pick} plan={plan} codeWhy variant="compact" onOpen={onOpen} onLocal={onLocal} rowWhy />
            ))}
          </ul>
          {hidden > 0 && (
            <button type="button" className="btn btn-small btn-ghost chat-more-all" onClick={() => setAll(true)}>
              Show {hidden} more
            </button>
          )}
        </div>
      )}
    </section>
  )
}

/** The loading skeleton: the shape of an answer, and a status line that moves on as the
 *  wait grows (chat.loadingText). Same height as a small answer, so nothing jumps. */
export function TurnSkeleton({ heading, startedAt }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 400)
    return () => clearInterval(timer)
  }, [])
  return (
    <div className="chat-turn chat-turn-assistant chat-turn-loading">
      <Avatar />
      <div className="chat-turn-body">
        {heading && <p className="chat-edit-heading">{heading}</p>}
        <p className="chat-loading-text" role="status">
          {loadingText(now - (startedAt ?? now))}
        </p>
        <div className="chat-skel-line" />
        <div className="chat-skel-line chat-skel-short" />
        <div className="chat-skel-cards" aria-hidden="true">
          <div className="chat-skel-card" />
          <div className="chat-skel-card" />
          <div className="chat-skel-card" />
        </div>
      </div>
    </div>
  )
}

export default function AssistantTurn({ entry, latest, busy, onOpen, onLocal, onRemoveChip, onAsk, onRetry }) {
  if (entry.pending) return <TurnSkeleton heading={entry.heading} startedAt={entry.startedAt} />

  if (entry.error) {
    return (
      <div className="chat-turn chat-turn-assistant">
        <Avatar />
        <div className="chat-turn-body">
          {entry.heading && <p className="chat-edit-heading">{entry.heading}</p>}
          <p className="chat-failed" role="alert">
            {entry.error}
          </p>
          {entry.request && (
            <button type="button" className="btn btn-small" disabled={busy} onClick={() => onRetry(entry)}>
              Try again
            </button>
          )}
        </div>
      </div>
    )
  }

  const { result } = entry
  const text = answerText(result)
  const picks = result.picks ?? []
  const layout = answerLayout(picks)
  const { taste, question } = moreSections(result)
  const nothingFits = result.status === 'nothing_fits' || (result.status !== 'off_topic' && picks.length === 0)
  // The backend's line, only over picks that show a relaxation (a nothing-fits answer
  // names what it dropped in its own words, and sends none).
  const note = answerNote(result)
  const titles = moreTitles(result.plan, taste)
  // A no-model answer's whys are all code's; a model answer's picks carry the model's.
  const codeWhy = result.status === 'no_model'
  const followUps = latest ? (result.follow_ups ?? []) : []

  return (
    <div className={`chat-turn chat-turn-assistant chat-status-${result.status}`}>
      <Avatar />
      <div className="chat-turn-body">
        {entry.heading && <p className="chat-edit-heading">{entry.heading}</p>}
        {result.status === 'no_model' && (
          <p className="chat-offline">
            <InfoIcon size={15} />
            {NO_MODEL_BANNER}
          </p>
        )}
        {text && <p className="chat-answer">{text}</p>}
        <PlanChips plan={result.plan} disabled={busy} onRemove={(chip) => onRemoveChip(entry, chip)} />
        {note && <p className="chat-relaxed-note">{note}</p>}

        {layout === 'compact' && (
          <ul className="chat-more-list chat-picks-compact" aria-label="The events this answer is about">
            {picks.map((pick) => (
              <ChatCard key={pick.event.id} pick={pick} plan={result.plan} codeWhy={codeWhy} variant="compact" onOpen={onOpen} onLocal={onLocal} rowWhy />
            ))}
          </ul>
        )}
        {layout !== 'none' && layout !== 'compact' && (
          <div className={`chat-picks chat-picks-${layout}`} data-count={picks.length}>
            {picks.map((pick) => (
              <ChatCard
                key={pick.event.id}
                pick={pick}
                plan={result.plan}
                codeWhy={codeWhy}
                variant={layout === 'hero' ? 'hero' : 'card'}
                onOpen={onOpen}
                onLocal={onLocal}
              />
            ))}
          </div>
        )}

        {nothingFits ? (
          <MoreRow title="Closest we found" picks={[...question, ...taste]} plan={result.plan} onOpen={onOpen} onLocal={onLocal} startOpen />
        ) : (
          <>
            <MoreRow title={titles.taste} picks={taste} plan={result.plan} onOpen={onOpen} onLocal={onLocal} startOpen={!onPhone()} />
            <MoreRow title={titles.question} picks={question} plan={result.plan} onOpen={onOpen} onLocal={onLocal} startOpen={!onPhone()} />
          </>
        )}

        {followUps.length > 0 && (
          <ul className="chat-follow-ups" aria-label="Ask next">
            {followUps.map((text) => (
              <li key={text}>
                <button type="button" className="chip chat-follow-up" disabled={busy} onClick={() => onAsk(text)}>
                  {text}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
