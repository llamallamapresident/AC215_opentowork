// Every filter at once, in a sheet (Modal `sheet`: from the right on wide screens, from
// the bottom on phones). It edits a draft: a tap changes only the draft and the live
// count on the button, "Show N events" applies the whole draft in one URL update, and
// closing it any other way (×, the backdrop, Escape) leaves the filters as they were.
// Its Reset clears the draft's filters (the search, which has its own box, stays).
//
// Each choice shows how many events picking it would give, with every other group
// applied (filters.js contextualCounts), so a chip never promises what it cannot show; a
// choice that would give none is disabled unless it is already on.
import { useId, useMemo, useState } from 'react'
import Modal, { ModalHeader } from '../Modal.jsx'
import Segmented from '../Segmented.jsx'
import MonthCalendar from '../JumpToDay.jsx'
import { SORT_OPTIONS } from './FilterBar.jsx'
import { CalendarIcon, ResetIcon } from '../icons.jsx'
import {
  ACCESS_OPTIONS,
  AUDIENCE_OPTIONS,
  CATEGORY_OPTIONS,
  DEFAULT_FILTERS,
  FORMAT_OPTIONS,
  MATCH_LABELS,
  MATCH_MEANING,
  MATCH_OPTIONS,
  PERK_OPTIONS,
  TIME_OPTIONS,
  WHEN_PRESETS,
  choiceLabel,
  contextualCounts,
  eventsPerDay,
  filterContext,
  isDayKey,
  isDefault,
  matchesFilters,
  toggleValue,
  whenLabel,
} from '../../filters.js'

const GROUP_SECTIONS = [
  { group: 'types', title: 'Type', options: CATEGORY_OPTIONS },
  { group: 'time', title: 'Time of day', options: TIME_OPTIONS },
  { group: 'format', title: 'Format', options: FORMAT_OPTIONS },
  { group: 'access', title: 'Cost & access', options: ACCESS_OPTIONS },
  { group: 'perks', title: 'Perks', options: PERK_OPTIONS },
  { group: 'audience', title: 'Audience', options: AUDIENCE_OPTIONS },
]

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

function Section({ title, hint, children, className = '' }) {
  const id = useId()
  return (
    <section className={`cat-sec ${className}`} aria-labelledby={id}>
      <h3 id={id} className="cat-sec-title">
        {title}
      </h3>
      {hint && <p className="cat-sec-hint">{hint}</p>}
      <div className="cat-opts" role="group" aria-labelledby={id}>
        {children}
      </div>
    </section>
  )
}

function Option({ on, count, onClick, children, className = '' }) {
  return (
    <button type="button" className={`chip cat-opt ${className}`} aria-pressed={on} disabled={!on && count === 0} onClick={onClick}>
      {children}
      {count != null && <span className="cat-count">{count}</span>}
    </button>
  )
}

/**
 * `events`: the whole feed; `filters` and `sort`: what is in force; `onApply(filters,
 * sort)`; `narrow`: phones, where the sheet also holds Sort.
 */
export default function FilterSheet({ open, onClose, events, filters, sort, personalized, onApply, narrow }) {
  const titleId = useId()
  const [draft, setDraft] = useState(filters)
  const [draftSort, setDraftSort] = useState(sort)
  const [pickDay, setPickDay] = useState(false)
  // Every opening starts from what is in force.
  const [wasOpen, setWasOpen] = useState(open)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) {
      setDraft(filters)
      setDraftSort(sort)
      setPickDay(false)
    }
  }

  const now = useMemo(() => new Date(), [open]) // eslint-disable-line react-hooks/exhaustive-deps
  const counts = useMemo(() => contextualCounts(events, draft, { now, personalized }), [events, draft, now, personalized])
  const dayCounts = useMemo(() => {
    const ctx = filterContext(draft, { now, personalized })
    return eventsPerDay((events ?? []).filter((e) => matchesFilters(e, draft, ctx, ['when'])), now)
  }, [events, draft, now, personalized])
  const sources = useMemo(() => {
    const ids = new Set([...(events ?? []).map((e) => e.source_id).filter(Boolean), ...draft.src])
    return [...ids].sort((a, b) => choiceLabel('src', a).localeCompare(choiceLabel('src', b)))
  }, [events, draft.src])

  const set = (changes) => setDraft((d) => ({ ...d, ...changes }))
  const toggle = (group, value) => set({ [group]: toggleValue(draft[group], value) })
  const sheetIsDefault = isDefault({ ...draft, q: '' })

  return (
    <Modal open={open} onClose={onClose} variant="sheet" labelledBy={titleId} className="cat-sheet">
      <ModalHeader title="Filters" id={titleId} onClose={onClose} closeLabel="Close without applying">
        {!sheetIsDefault && (
          <button type="button" className="btn btn-small btn-ghost cat-reset" onClick={() => setDraft({ ...DEFAULT_FILTERS, q: draft.q })}>
            <ResetIcon size={14} />
            Reset
          </button>
        )}
      </ModalHeader>

      <div className="modal-body cat-sheet-body">
        {narrow && (
          <Section title="Sort by">
            <Segmented ariaLabel="Sort" value={draftSort} onChange={setDraftSort} options={SORT_OPTIONS} className="cat-seg-wide" />
          </Section>
        )}

        <Section title="When">
          {WHEN_PRESETS.map((preset) => (
            <Option key={preset.value} on={draft.when === preset.value} count={counts.when[preset.value]} onClick={() => set({ when: preset.value })}>
              {preset.label}
            </Option>
          ))}
          {isDayKey(draft.when) && (
            <Option on count={null} onClick={() => setPickDay((v) => !v)}>
              <CalendarIcon size={14} />
              {whenLabel(draft.when)}
            </Option>
          )}
          <button type="button" className="chip cat-opt cat-opt-ghost" aria-expanded={pickDay} onClick={() => setPickDay((v) => !v)}>
            <CalendarIcon size={14} />
            {pickDay ? 'Hide calendar' : 'Pick a day'}
          </button>
          {pickDay && (
            <div className="cat-sheet-calendar">
              <MonthCalendar
                counts={dayCounts}
                selected={isDayKey(draft.when) ? draft.when : null}
                onPick={(key) => {
                  set({ when: key })
                  setPickDay(false)
                }}
              />
            </div>
          )}
        </Section>

        <Section
          title="Match"
          hint={
            personalized
              ? `${MATCH_MEANING} Here: ${plural(counts.match.top, 'top pick')}, ${counts.match.good} good or better.`
              : 'Rate a few events on Discover to unlock matches.'
          }
        >
          <Segmented
            ariaLabel="Match"
            value={personalized ? draft.match : 'all'}
            onChange={(match) => set({ match })}
            className="cat-seg-wide"
            options={MATCH_OPTIONS.map((value) => ({
              value,
              label: MATCH_LABELS[value],
              disabled: !personalized && value !== 'all',
              title: !personalized && value !== 'all' ? 'Rate a few events on Discover to unlock matches' : undefined,
            }))}
          />
        </Section>

        {GROUP_SECTIONS.map(({ group, title, options }) => (
          <Section key={group} title={title}>
            {options.map((value) => (
              <Option key={value} on={draft[group].includes(value)} count={counts[group][value] ?? 0} onClick={() => toggle(group, value)}>
                {group === 'types' && <span className={`type-dot type-dot-${value}`} aria-hidden="true" />}
                {choiceLabel(group, value)}
              </Option>
            ))}
          </Section>
        ))}

        <Section title="Organizer">
          {sources.map((value) => (
            <Option key={value} on={draft.src.includes(value)} count={counts.src[value] ?? 0} onClick={() => toggle('src', value)}>
              {choiceLabel('src', value)}
            </Option>
          ))}
        </Section>
      </div>

      <div className="modal-foot cat-sheet-foot">
        <span className="sr-only" role="status">
          {plural(counts.total, 'event')} match
        </span>
        <button type="button" className="btn btn-primary cat-apply" onClick={() => onApply(draft, draftSort)}>
          Show {plural(counts.total, 'event')}
        </button>
      </div>
    </Modal>
  )
}
