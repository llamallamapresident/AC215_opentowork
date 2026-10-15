// Filter Discover by tag. The Tags button opens a menu that first asks what a pick
// should do, Show only or Hide, then offers two ways to pick:
//   - type, and matching tag names come up as you type (arrow keys and Enter work);
//   - or tap one of the recommended tags: those of events the user saved or hearted,
//     or the most common ones until there are any (filters.js recommendedTags).
// Tags people look for on purpose (free food) are always offered as Quick picks, even
// when they are not among the most common.
// An event shows when it has any of the Show only tags and none of the hidden ones. A tag
// is in at most one of the two lists. Both show as chips under the toolbar (FilterChips)
// and live in the URL as ?tags= and ?hide_tags= (useFilters.js).
import { useId, useMemo, useRef, useState } from 'react'
import Dropdown from './Dropdown.jsx'
import { ChevronIcon, CloseIcon, EyeOffIcon, TagIcon } from './icons.jsx'
import { recommendedTags, suggestTags, tagCounts, toggleIn } from '../filters.js'
import { prettyTag } from '../format.js'

// Always offered at the top of the menu, when some event has them.
const QUICK_PICKS = ['free-food']

/** The Tags button and its menu. `events` is the whole feed, before any filter. */
export default function TagFilter({ events, filters, update }) {
  const { tags, hideTags } = filters
  const active = tags.length + hideTags.length
  const counts = useMemo(() => tagCounts(events), [events])
  const taken = useMemo(() => [...tags, ...hideTags], [tags, hideTags])
  const quick = useMemo(
    () => QUICK_PICKS.filter((tag) => !taken.includes(tag)).map((tag) => counts.find((c) => c.tag === tag)).filter(Boolean),
    [counts, taken],
  )
  const recommended = useMemo(() => recommendedTags(events, [...taken, ...QUICK_PICKS]), [events, taken])

  const label = (
    <>
      <TagIcon />
      Tags
      {active > 0 && <span className="count-badge">{active}</span>}
      <ChevronIcon />
    </>
  )

  // Picks inside the open menu do not animate the page (useFilters.js).
  function pick(tag, where) {
    const { show, hide } = toggleIn(tag, where, { show: tags, hide: hideTags })
    update({ tags: show, hideTags: hide }, { animate: false })
  }

  return (
    <Dropdown
      label={label}
      ariaLabel={`Filter by tag${active ? `, ${active} set` : ''}`}
      buttonClassName="btn btn-small toolbar-button"
      align="right"
      menuClassName="tag-menu"
    >
      <TagMenu counts={counts} quick={quick} recommended={recommended} filters={filters} taken={taken} pick={pick} />
    </Dropdown>
  )
}

function TagMenu({ counts, quick, recommended, filters, taken, pick }) {
  const [mode, setMode] = useState('show') // what a pick does: 'show' (only) or 'hide'
  const [typed, setTyped] = useState('')
  const [active, setActive] = useState(0) // highlighted suggestion
  const listId = useId()
  const input = useRef(null)
  const suggestions = suggestTags(counts, typed, taken)
  const hiding = mode === 'hide'

  function add(tag) {
    pick(tag, mode)
    setTyped('')
    setActive(0)
  }

  function onKeyDown(e) {
    if (e.key === 'ArrowDown' && suggestions.length) {
      e.preventDefault()
      setActive((i) => (i + 1) % suggestions.length)
    } else if (e.key === 'ArrowUp' && suggestions.length) {
      e.preventDefault()
      setActive((i) => (i - 1 + suggestions.length) % suggestions.length)
    } else if (e.key === 'Enter' && suggestions[active]) {
      e.preventDefault()
      add(suggestions[active].tag)
    }
  }

  return (
    <>
      <div className="mode-switch" role="radiogroup" aria-label="Picking a tag will">
        {[
          ['show', 'Show only'],
          ['hide', 'Hide'],
        ].map(([key, text]) => (
          <button
            key={key}
            type="button"
            role="radio"
            aria-checked={mode === key}
            className={mode === key ? 'on' : ''}
            onClick={() => {
              setMode(key)
              input.current?.focus() // back to typing, in the new mode
            }}
          >
            {key === 'hide' && <EyeOffIcon size={12} />}
            {text}
          </button>
        ))}
      </div>

      <div className="tag-input">
        <input
          ref={input}
          autoFocus
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value)
            setActive(0)
          }}
          onKeyDown={onKeyDown}
          placeholder={hiding ? 'Type a tag to hide…' : 'Type a tag: ai, free food, workshop…'}
          aria-label={hiding ? 'Find a tag to hide' : 'Find a tag'}
          role="combobox"
          aria-expanded={suggestions.length > 0}
          aria-controls={listId}
          aria-activedescendant={suggestions.length ? `${listId}-${active}` : undefined}
          aria-autocomplete="list"
        />
      </div>

      {typed.trim() && (
        <ul className="tag-suggestions" id={listId} role="listbox" aria-label="Matching tags">
          {suggestions.length === 0 && <li className="menu-empty">No tag matches “{typed.trim()}”.</li>}
          {suggestions.map(({ tag, count }, i) => (
            <li
              key={tag}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? 'active' : ''}
              onMouseEnter={() => setActive(i)}
              onClick={() => add(tag)}
            >
              <span className="suggestion-name">
                {hiding && <EyeOffIcon size={12} />}
                {prettyTag(tag)}
              </span>
              <span className="tag-count">{count}</span>
            </li>
          ))}
        </ul>
      )}

      {quick.length > 0 && (
        <section>
          <h4 className="menu-heading">Quick picks</h4>
          <div className="tag-choices">
            {quick.map(({ tag, count }) => (
              <button key={tag} type="button" className={`tag tag-choice tag-quick${hiding ? ' tag-choice-hide' : ''}`} onClick={() => add(tag)}>
                {hiding ? '−' : '+'} {prettyTag(tag)} <span className="tag-count">{count}</span>
              </button>
            ))}
          </div>
        </section>
      )}

      {recommended.tags.length > 0 && (
        <section>
          <h4 className="menu-heading">{recommended.personal ? 'Recommended for you' : 'Popular right now'}</h4>
          <div className="tag-choices">
            {recommended.tags.map((tag) => (
              <button key={tag} type="button" className={`tag tag-choice${hiding ? ' tag-choice-hide' : ''}`} onClick={() => add(tag)}>
                {hiding ? '−' : '+'} {prettyTag(tag)}
              </button>
            ))}
          </div>
        </section>
      )}

      {filters.tags.length > 0 && (
        <section>
          <h4 className="menu-heading">Showing only · events with any of these</h4>
          <div className="tag-choices">
            {filters.tags.map((tag) => (
              <button key={tag} type="button" className="tag tag-selected" aria-label={`Stop showing only ${prettyTag(tag)}`} onClick={() => pick(tag, 'show')}>
                {prettyTag(tag)} <CloseIcon size={10} />
              </button>
            ))}
          </div>
        </section>
      )}

      {filters.hideTags.length > 0 && (
        <section>
          <h4 className="menu-heading">Hidden</h4>
          <div className="tag-choices">
            {filters.hideTags.map((tag) => (
              <button key={tag} type="button" className="tag tag-hidden" aria-label={`Stop hiding ${prettyTag(tag)}`} onClick={() => pick(tag, 'hide')}>
                <EyeOffIcon size={11} /> {prettyTag(tag)} <CloseIcon size={10} />
              </button>
            ))}
          </div>
        </section>
      )}
    </>
  )
}
