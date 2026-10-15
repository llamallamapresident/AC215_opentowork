// Discover's active type and tag filters as chips under the toolbar, each removable with
// a click, plus Clear filters when there are several. Types show in their own color;
// hidden types and tags are struck through, with the eye-off icon.
import { CloseIcon, EyeOffIcon } from './icons.jsx'
import { prettyType } from '../filters.js'
import { prettyTag } from '../format.js'

export default function FilterChips({ filters, update }) {
  const { types, tags, hideTypes, hideTags } = filters
  const total = types.length + tags.length + hideTypes.length + hideTags.length
  if (total === 0) return null
  const without = (list, item) => list.filter((x) => x !== item)

  return (
    <div className="filter-chips" aria-label="Active filters">
      {types.map((type) => (
        <button
          key={`type-${type}`}
          type="button"
          className={`tag chip-type chip-type-${type}`}
          aria-label={`Stop showing only ${prettyType(type)}`}
          onClick={() => update({ types: without(types, type) })}
        >
          Type: {prettyType(type)} <CloseIcon size={10} />
        </button>
      ))}
      {tags.map((tag) => (
        <button
          key={`tag-${tag}`}
          type="button"
          className="tag tag-selected"
          aria-label={`Stop showing only ${prettyTag(tag)}`}
          onClick={() => update({ tags: without(tags, tag) })}
        >
          {prettyTag(tag)} <CloseIcon size={10} />
        </button>
      ))}
      {hideTypes.map((type) => (
        <button
          key={`hide-type-${type}`}
          type="button"
          className="tag tag-hidden"
          aria-label={`Stop hiding type ${prettyType(type)}`}
          onClick={() => update({ hideTypes: without(hideTypes, type) })}
        >
          <EyeOffIcon size={11} /> <s>Type: {prettyType(type)}</s> <CloseIcon size={10} />
        </button>
      ))}
      {hideTags.map((tag) => (
        <button
          key={`hide-tag-${tag}`}
          type="button"
          className="tag tag-hidden"
          aria-label={`Stop hiding ${prettyTag(tag)}`}
          onClick={() => update({ hideTags: without(hideTags, tag) })}
        >
          <EyeOffIcon size={11} /> <s>{prettyTag(tag)}</s> <CloseIcon size={10} />
        </button>
      ))}
      {total > 1 && (
        <button type="button" className="link-button" onClick={() => update({ types: [], tags: [], hideTypes: [], hideTags: [] })}>
          Clear filters
        </button>
      )}
    </div>
  )
}
