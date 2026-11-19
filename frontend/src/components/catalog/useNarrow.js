// Whether the window is phone-sized (600px and under, the width where the tab bar takes
// over: styles.css --tabbar-h). Catalog lays its controls out differently there, and two
// copies of the controls hidden by CSS would mean two search boxes with their own state.
import { useEffect, useState } from 'react'

export const NARROW_QUERY = '(max-width: 600px)'

const matches = () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(NARROW_QUERY).matches : false)

export function useNarrow() {
  const [narrow, setNarrow] = useState(matches)
  useEffect(() => {
    const query = window.matchMedia?.(NARROW_QUERY)
    if (!query) return undefined
    const onChange = () => setNarrow(query.matches)
    onChange()
    query.addEventListener('change', onChange)
    return () => query.removeEventListener('change', onChange)
  }, [])
  return narrow
}
