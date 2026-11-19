// A segmented control: two to five choices side by side, one of them on, and a
// highlight that slides to the chosen one. Catalog's sort (Date | For you) and view
// (List | Map), the filter sheet's Match ladder, Social's Plans | Friends.
//
//   <Segmented ariaLabel="Sort" value={sort} onChange={setSort}
//              options={[{ value: 'date', label: 'Date' }, { value: 'match', label: 'For you' }]} />
//
// An option is { value, label, icon?, disabled?, title? }; `icon` is an element drawn
// before the label (icons.jsx). The segments are equal widths, as wide as the longest
// label. It is a radio group: Tab reaches the chosen option, the arrow keys (and Home and
// End) move the choice, skipping disabled options; a disabled option keeps its `title`
// as a tooltip that says why. `size` is 'sm' or 'md'. `transitionName` gives it a
// view-transition-name, for a control that should stay put while the page changes
// around it; none by default, since a name must be unique among rendered elements.
import { useRef } from 'react'

export default function Segmented({ options, value, onChange, ariaLabel, size = 'md', transitionName, className = '' }) {
  const buttons = useRef([])
  const index = options.findIndex((option) => option.value === value)
  const enabled = options.map((option, i) => (option.disabled ? -1 : i)).filter((i) => i >= 0)
  // The option Tab lands on: the chosen one, or the first that can be chosen.
  const tabStop = index >= 0 && !options[index].disabled ? index : enabled[0]

  function choose(i) {
    const option = options[i]
    if (!option || option.disabled) return
    buttons.current[i]?.focus()
    if (option.value !== value) onChange(option.value)
  }

  function onKeyDown(e) {
    if (enabled.length === 0) return
    const first = enabled[0]
    const last = enabled[enabled.length - 1]
    const from = enabled.indexOf(index) // -1 when nothing (or a disabled option) is chosen
    let to = null
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') to = from < 0 ? first : enabled[(from + 1) % enabled.length]
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') to = from < 0 ? last : enabled[(from - 1 + enabled.length) % enabled.length]
    else if (e.key === 'Home') to = first
    else if (e.key === 'End') to = last
    if (to === null) return
    e.preventDefault()
    choose(to)
  }

  return (
    <div
      className={`seg seg-${size}${className ? ` ${className}` : ''}`}
      role="radiogroup"
      aria-label={ariaLabel}
      onKeyDown={onKeyDown}
      style={{
        '--seg-count': options.length,
        '--seg-index': Math.max(index, 0),
        ...(transitionName ? { viewTransitionName: transitionName } : null),
      }}
    >
      {index >= 0 && <span className="seg-thumb" aria-hidden="true" />}
      {options.map((option, i) => (
        <button
          key={option.value}
          ref={(el) => {
            buttons.current[i] = el
          }}
          type="button"
          role="radio"
          className="seg-option"
          aria-checked={i === index}
          aria-disabled={option.disabled || undefined}
          tabIndex={i === tabStop ? 0 : -1}
          title={option.title}
          onClick={() => choose(i)}
        >
          {option.icon}
          <span className="seg-label">{option.label}</span>
        </button>
      ))}
    </div>
  )
}
