// theme.js: the saved choice, the default, and what applying it puts on the document.
import { beforeEach, describe, expect, it } from 'vitest'
import { DEFAULT_THEME, applyTheme, getTheme, setTheme } from './theme.js'

beforeEach(() => {
  localStorage.clear()
  delete document.documentElement.dataset.theme
})

describe('theme', () => {
  it('is dark until the user chooses, and ignores a value it does not know', () => {
    expect(getTheme()).toBe('dark')
    expect(DEFAULT_THEME).toBe('dark')
    localStorage.setItem('yardbird.theme', 'sepia')
    expect(getTheme()).toBe('dark')
  })

  it('saves and applies a choice, and reads it back', () => {
    expect(setTheme('light')).toBe('light')
    expect(getTheme()).toBe('light')
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(document.documentElement.style.colorScheme).toBe('light')
    setTheme('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('refuses an unknown theme', () => {
    expect(() => setTheme('sepia')).toThrow(/unknown theme/)
    expect(getTheme()).toBe('dark')
  })

  it('applyTheme alone changes the document, not the saved choice', () => {
    applyTheme('light')
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(getTheme()).toBe('dark')
  })
})
