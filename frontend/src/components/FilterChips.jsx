// Discover's active type and tag filters as chips under the toolbar, each removable with
// a click, plus Clear filters when there are several. Types show in their own color.
import { CloseIcon } from './icons.jsx'
import { prettyType } from '../filters.js'
import { prettyTag } from '../format.js'

export default function FilterChips({ filters, update }) {
  const { types, tags } = filters
  if (types.length + tags.length === 0) return null
  return (
    <div className="filter-chips" aria-label="Active filters">
      {types.map((type) => (
        <button
          key={`type-${type}`}
          type="button"
          className={`tag chip-type chip-type-${type}`}
          aria-label={`Remove type ${prettyType(type)}`}
          onClick={() => update({ types: types.filter((t) => t !== type) })}
        >
          Type: {prettyType(type)} <CloseIcon size={10} />
        </button>
      ))}
      {tags.map((tag) => (
        <button
          key={`tag-${tag}`}
          type="button"
          className="tag tag-selected"
          aria-label={`Remove tag ${prettyTag(tag)}`}
          onClick={() => update({ tags: tags.filter((t) => t !== tag) })}
        >
          {prettyTag(tag)} <CloseIcon size={10} />
        </button>
      ))}
      {types.length + tags.length > 1 && (
        <button type="button" className="link-button" onClick={() => update({ types: [], tags: [] })}>
          Clear filters
        </button>
      )}
    </div>
  )
}
