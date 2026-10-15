// Discover's filters, kept in the URL so Back and shared links keep them:
//   ?q=      the search          ?types=a,b   the types          ?tags=a,b   the tags
//                                ?hide_types=  types to hide     ?hide_tags=  tags to hide
//
// Every change is one URL update. react-router builds each update from the URL as it
// was when the page last rendered, so two updates in the same click (say, clearing the
// search and then the tags) would undo each other; `update` takes them all at once.
import { useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { NO_FILTERS, parseTags } from './filters.js'

// filters field -> URL parameter
const PARAM = { q: 'q', types: 'types', tags: 'tags', hideTypes: 'hide_types', hideTags: 'hide_tags' }

export function useFilters() {
  const [params, setParams] = useSearchParams()
  const filters = useMemo(
    () => ({
      q: params.get('q') ?? '',
      types: parseTags(params.get('types')),
      tags: parseTags(params.get('tags')),
      hideTypes: parseTags(params.get('hide_types')),
      hideTags: parseTags(params.get('hide_tags')),
    }),
    [params],
  )

  /**
   * update({ tags: ['ai'] }) or update({ tags: [], hideTags: ['ai'] }). Lists are joined
   * with commas; empty values leave the URL. `animate`: glide the list into place. Off for
   * picks inside an open menu, where a page-wide transition would swallow a quick second click.
   */
  function update(changes, { animate = true } = {}) {
    setParams(
      (next) => {
        for (const [key, value] of Object.entries(changes)) {
          const text = Array.isArray(value) ? value.join(',') : value
          if (text.trim()) next.set(PARAM[key], text)
          else next.delete(PARAM[key])
        }
        return next
      },
      { replace: true, viewTransition: animate },
    )
  }

  const clearAll = () => update(NO_FILTERS)

  return { filters, update, clearAll }
}
