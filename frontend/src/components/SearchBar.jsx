// The keyword search on Discover. What is typed shows at once; the URL (?q=) and the list
// follow 250ms after the last keystroke, inside a view transition, so the tiles glide into
// their new places instead of jumping on every letter. Back and shared links keep the
// search, because it lives in the URL.
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CloseIcon, SearchIcon } from './icons.jsx'

const DEBOUNCE_MS = 250

/** [query, setQuery], kept in the URL as ?q=. */
export function useQuery() {
  const [params, setParams] = useSearchParams()
  const query = params.get('q') ?? ''
  function setQuery(next) {
    setParams(
      (p) => {
        if (next.trim()) p.set('q', next)
        else p.delete('q')
        return p
      },
      { replace: true, viewTransition: true },
    )
  }
  return [query, setQuery]
}

export default function SearchBar({ query, onChange }) {
  const [value, setValue] = useState(query)
  const pushed = useRef(query) // the last value sent to the URL
  const timer = useRef(null)

  // The URL changed without us (Back, a link): show its query.
  useEffect(() => {
    if (query !== pushed.current) {
      pushed.current = query
      setValue(query)
    }
  }, [query])

  useEffect(() => () => clearTimeout(timer.current), [])

  function push(next) {
    clearTimeout(timer.current)
    pushed.current = next
    onChange(next)
  }

  function onInput(e) {
    const next = e.target.value
    setValue(next)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => push(next), DEBOUNCE_MS)
  }

  return (
    <div className={`search${value ? ' search-filled' : ''}`} role="search">
      <SearchIcon />
      <input
        type="search"
        value={value}
        onChange={onInput}
        onKeyDown={(e) => {
          if (e.key === 'Enter') push(value)
          if (e.key === 'Escape' && value) {
            e.stopPropagation() // do not also close the panel
            setValue('')
            push('')
          }
        }}
        placeholder="Search events, places, topics…"
        aria-label="Search events"
        enterKeyHint="search"
      />
      {value && (
        <button
          type="button"
          className="search-clear"
          aria-label="Clear search"
          onClick={() => {
            setValue('')
            push('')
          }}
        >
          <CloseIcon />
        </button>
      )}
    </div>
  )
}
