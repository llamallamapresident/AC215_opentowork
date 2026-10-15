// Filter Discover by tag. The Tags button opens a menu with two ways to pick:
//   - type, and matching tag names come up as you type (arrow keys and Enter work);
//   - or tap one of the recommended tags: those of events the user saved or hearted,
//     or the most common ones until there are any (filters.js recommendedTags).
// Selected tags show as chips under the toolbar (SelectedTags), each removable. An event
// shows when it has any of them. They live in the URL as ?tags=a,b.
import { useId, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Dropdown from './Dropdown.jsx'
import { ChevronIcon, CloseIcon, TagIcon } from './icons.jsx'
import { parseTags, recommendedTags, suggestTags, tagCounts } from '../filters.js'
import { prettyTag } from '../format.js'

/** [tags, setTags], kept in the URL as ?tags=a,b. */
export function useTags() {
  const [params, setParams] = useSearchParams()
  const tags = useMemo(() => parseTags(params.get('tags')), [params])
  // `animate`: glide the list into place. Off for picks inside the open menu, where a
  // page-wide transition would swallow a quick second click.
  function setTags(next, { animate = true } = {}) {
    setParams(
      (p) => {
        if (next.length) p.set('tags', next.join(','))
        else p.delete('tags')
        return p
      },
      { replace: true, viewTransition: animate },
    )
  }
  return [tags, setTags]
}

/** The Tags button and its menu. `events` is the whole feed, before any filter. */
export default function TagFilter({ events, selected, onChange }) {
  const counts = useMemo(() => tagCounts(events), [events])
  const recommended = useMemo(() => recommendedTags(events, selected), [events, selected])

  const label = (
    <>
      <TagIcon />
      Tags
      {selected.length > 0 && <span className="count-badge">{selected.length}</span>}
      <ChevronIcon />
    </>
  )

  return (
    <Dropdown label={label} ariaLabel={`Filter by tag${selected.length ? `, ${selected.length} selected` : ''}`} buttonClassName="btn btn-small toolbar-button" menuClassName="tag-menu">
      <TagMenu counts={counts} recommended={recommended} selected={selected} onChange={onChange} />
    </Dropdown>
  )
}

function TagMenu({ counts, recommended, selected, onChange }) {
  const [typed, setTyped] = useState('')
  const [active, setActive] = useState(0) // highlighted suggestion
  const listId = useId()
  const suggestions = suggestTags(counts, typed, selected)

  function add(tag) {
    onChange([...selected, tag], { animate: false })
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
    } else if (e.key === 'Backspace' && !typed && selected.length) {
      onChange(selected.slice(0, -1), { animate: false })
    }
  }

  return (
    <>
      <div className="tag-input">
        <input
          autoFocus
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value)
            setActive(0)
          }}
          onKeyDown={onKeyDown}
          placeholder="Type a tag: ai, free food, workshop…"
          aria-label="Find a tag"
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
              <span>{prettyTag(tag)}</span>
              <span className="tag-count">{count}</span>
            </li>
          ))}
        </ul>
      )}

      {recommended.tags.length > 0 && (
        <section>
          <h4 className="menu-heading">{recommended.personal ? 'Recommended for you' : 'Popular right now'}</h4>
          <div className="tag-choices">
            {recommended.tags.map((tag) => (
              <button key={tag} type="button" className="tag tag-choice" onClick={() => add(tag)}>
                + {prettyTag(tag)}
              </button>
            ))}
          </div>
        </section>
      )}

      {selected.length > 0 && (
        <section>
          <h4 className="menu-heading">Selected · events with any of these</h4>
          <div className="tag-choices">
            {selected.map((tag) => (
              <button
                key={tag}
                type="button"
                className="tag tag-selected"
                aria-label={`Remove ${prettyTag(tag)}`}
                onClick={() => onChange(selected.filter((t) => t !== tag), { animate: false })}
              >
                {prettyTag(tag)} <CloseIcon size={10} />
              </button>
            ))}
          </div>
        </section>
      )}
    </>
  )
}

/** The selected tags as chips under the toolbar, each one removable. */
export function SelectedTags({ selected, onChange }) {
  if (selected.length === 0) return null
  return (
    <div className="selected-tags" aria-label="Tag filters">
      {selected.map((tag) => (
        <button
          key={tag}
          type="button"
          className="tag tag-selected"
          aria-label={`Remove tag ${prettyTag(tag)}`}
          onClick={() => onChange(selected.filter((t) => t !== tag))}
        >
          {prettyTag(tag)} <CloseIcon size={10} />
        </button>
      ))}
      {selected.length > 1 && (
        <button type="button" className="link-button" onClick={() => onChange([])}>
          Clear tags
        </button>
      )}
    </div>
  )
}
