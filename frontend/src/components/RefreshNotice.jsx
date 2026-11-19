// A refresh that failed over a list the page still shows (useEventList `refreshFailed`):
// one small pill above the list, so the user knows what they see may be out of date, and
// a way to try again. It sticks under the top bar while the page scrolls (a page comes
// back at its old scroll position, past the top of the list), until a retry works or the
// user dismisses it. A list that never loaded shows the page's own error state instead.
//
//   const { refreshFailed, retrying, reload } = useEventList('feed', loadFeed)
//   {refreshFailed && <RefreshNotice onRetry={reload} retrying={retrying} />}
import { useState } from 'react'
import { CloseIcon, ResetIcon } from './icons.jsx'

export default function RefreshNotice({ onRetry, retrying = false, className = '' }) {
  const [dismissed, setDismissed] = useState(false)
  if (dismissed) return null
  return (
    <div className={`refresh-notice${className ? ` ${className}` : ''}`} role="status">
      <ResetIcon size={14} />
      <span>
        Couldn't refresh<span className="refresh-notice-more">. This is the list from earlier.</span>
      </span>
      <button type="button" className="refresh-notice-retry" onClick={onRetry} disabled={retrying}>
        {retrying ? 'Retrying…' : 'Retry'}
      </button>
      <button type="button" className="refresh-notice-close" aria-label="Dismiss" title="Dismiss" onClick={() => setDismissed(true)}>
        <CloseIcon size={12} />
      </button>
    </div>
  )
}
