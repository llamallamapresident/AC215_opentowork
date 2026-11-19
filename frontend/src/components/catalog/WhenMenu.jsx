// The date window: presets (Today … Any date, each with how many events it would show)
// above a month calendar for one day. The button says the window in force: "Next 2
// weeks". On wide screens it opens a menu under the button; on phones (`chip`) it is the
// first chip of the chip row and opens the same choices in a bottom sheet, where a menu
// would run under the tab bar.
import { useId, useState } from 'react'
import Dropdown from '../Dropdown.jsx'
import Modal, { ModalHeader } from '../Modal.jsx'
import MonthCalendar from '../JumpToDay.jsx'
import { CalendarIcon, CheckIcon, ChevronIcon } from '../icons.jsx'
import { DEFAULT_WHEN, WHEN_PRESETS, isDayKey, whenLabel } from '../../filters.js'

/** The presets and the calendar; `pick(when)` chooses one and closes. */
function WhenChoices({ value, counts, dayCounts, pick }) {
  return (
    <>
      <ul className="cat-when-presets" aria-label="Date presets">
        {WHEN_PRESETS.map((preset) => {
          const on = preset.value === value
          return (
            <li key={preset.value}>
              <button type="button" className="cat-when-option" aria-pressed={on} onClick={() => pick(preset.value)}>
                <span className="cat-when-check" aria-hidden="true">
                  {on && <CheckIcon size={13} />}
                </span>
                {preset.label}
                {counts?.[preset.value] != null && <span className="cat-count">{counts[preset.value]}</span>}
              </button>
            </li>
          )
        })}
      </ul>
      <div className="cat-when-calendar">
        <p className="menu-heading">Or pick a day</p>
        <MonthCalendar counts={dayCounts} selected={isDayKey(value) ? value : null} onPick={pick} />
      </div>
    </>
  )
}

/**
 * `value`: the `when` in force; `onChange(when)`; `counts`: events per preset (filters.js
 * contextualCounts().when); `dayCounts`: Map of day -> events starting then; `chip`: the
 * phone's chip and sheet.
 */
export default function WhenMenu({ value, onChange, counts, dayCounts, chip = false }) {
  if (chip) return <WhenChip value={value} onChange={onChange} counts={counts} dayCounts={dayCounts} />
  const changed = value !== DEFAULT_WHEN
  return (
    <Dropdown
      label={
        <>
          <CalendarIcon />
          <span className="cat-when-label">{whenLabel(value)}</span>
          <ChevronIcon />
        </>
      }
      ariaLabel={`Dates: ${whenLabel(value)}`}
      buttonClassName={`btn btn-small cat-tool${changed ? ' cat-tool-on' : ''}`}
      menuClassName="cat-when-menu"
    >
      {(close) => (
        <WhenChoices
          value={value}
          counts={counts}
          dayCounts={dayCounts}
          pick={(when) => {
            close()
            if (when !== value) onChange(when)
          }}
        />
      )}
    </Dropdown>
  )
}

function WhenChip({ value, onChange, counts, dayCounts }) {
  const [open, setOpen] = useState(false)
  const titleId = useId()
  return (
    <>
      <button
        type="button"
        className={`chip cat-chip cat-when-chip${value !== DEFAULT_WHEN ? ' on' : ''}`}
        aria-label={`Dates: ${whenLabel(value)}`}
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
      >
        <span className="cat-when-label">{whenLabel(value)}</span>
        <ChevronIcon />
      </button>
      <Modal open={open} onClose={() => setOpen(false)} variant="sheet" labelledBy={titleId} className="cat-when-sheet">
        <ModalHeader title="Dates" id={titleId} onClose={() => setOpen(false)} />
        <WhenChoices
          value={value}
          counts={counts}
          dayCounts={dayCounts}
          pick={(when) => {
            setOpen(false)
            if (when !== value) onChange(when)
          }}
        />
      </Modal>
    </>
  )
}
