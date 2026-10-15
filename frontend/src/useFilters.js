// Discover's filters, kept in the URL so Back and shared links keep them:
//   ?q=      the search          ?types=a,b   the types          ?tags=a,b   the tags
//
// Every change is one URL update. react-router builds each update from the URL as it
// was when the page last rendered, so two updates in the same click (say, clearing the
// search and then the tags) would undo each other; `update` takes them all at once.
import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { parseTags } from './filters.js'

export function useFilters() {
  const [params, setParams] = useSearchParams()
  const filters = useMemo(
    () => ({ q: params.get('q') ?? '', types: parseTags(params.get('types')), tags: parseTags(params.get('tags')) }),
    [params],
  )

  /**
   * update({ tags: ['ai'] }) or update({ q: '', types: [], tags: [] }). Lists are joined
   * with commas; empty values leave the URL. `animate`: glide the list into place. Off for
   * picks inside an open menu, where a page-wide transition would swallow a quick second click.
   */
  function update(changes, { animate = true } = {}) {
    setParams(
      (next) => {
        for (const [key, value] of Object.entries(changes)) {
          const text = Array.isArray(value) ? value.join(',') : value
          if (text.trim()) next.set(key, text)
          else next.delete(key)
        }
        return next
      },
      { replace: true, viewTransition: animate },
    )
  }

  const clearAll = () => update({ q: '', types: [], tags: [] })

  return { filters, update, clearAll }
}
