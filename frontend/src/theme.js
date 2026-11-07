// Dark or light. The choice is per browser (localStorage) and is applied as data-theme on
// <html>, so styles.css can swap its tokens (:root[data-theme="light"]), and as
// color-scheme, so form controls and scrollbars follow. Dark is the default, the look the
// app has always had; nothing follows the OS setting, because a user who never chose
// should see the app as designed, and the deck's art is drawn for a dark page.
import { useState } from 'react'

const KEY = 'yardbird.theme'
export const THEMES = ['dark', 'light']
export const DEFAULT_THEME = 'dark'

/** The saved choice, or the default. */
export function getTheme() {
  try {
    const saved = localStorage.getItem(KEY)
    return THEMES.includes(saved) ? saved : DEFAULT_THEME
  } catch {
    return DEFAULT_THEME // storage blocked
  }
}

/** Put the theme on the document. main.jsx calls it before the first render, so the
 *  page never flashes the other theme. */
export function applyTheme(theme) {
  const root = document.documentElement
  root.dataset.theme = theme
  root.style.colorScheme = theme
}

/** Save and apply. */
export function setTheme(theme) {
  if (!THEMES.includes(theme)) throw new Error(`unknown theme ${theme}; one of ${THEMES.join(', ')}`)
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    // Storage blocked: the choice lasts for this page.
  }
  applyTheme(theme)
  return theme
}

/** The theme as state, with a setter that saves and applies it. */
export function useTheme() {
  const [theme, set] = useState(getTheme)
  return [theme, (next) => set(setTheme(next))]
}
