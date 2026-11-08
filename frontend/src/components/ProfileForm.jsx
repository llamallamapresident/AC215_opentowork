// The questionnaire's questions, as pieces that both the onboarding wizard (/welcome,
// one step at a time) and the profile page (/profile, all at once) render. Each takes
// the form (profile.js emptyProfile's shape) and a setter that accepts an updater
// function, and owns one part of it. STEPS lists them in the order they are asked.
import { useState } from 'react'
import { CATEGORIES, LIMITS, SOURCES, TAG_GROUPS, joinList, splitList, toggle, toggleCategory } from '../profile.js'
import { CheckIcon } from './icons.jsx'

/** One toggleable choice: a pill that is on or off, read by screen readers as pressed. */
function Pick({ on, onClick, disabled = false, title, small = false, className = '', children }) {
  return (
    <button
      type="button"
      className={`pick${on ? ' on' : ''}${small ? ' pick-small' : ''}${className ? ` ${className}` : ''}`}
      aria-pressed={on}
      disabled={disabled}
      title={title}
      onClick={onClick}
    >
      {on && <CheckIcon size={12} />}
      {children}
    </button>
  )
}

/** Kinds of events. Picking a category reveals its subcategories under it. */
export function KindsPicker({ form, setForm }) {
  const full = form.subcategories.length >= LIMITS.subcategories
  return (
    <div className="pick-groups">
      {CATEGORIES.map((category) => {
        const on = form.categories.includes(category.slug)
        return (
          <div key={category.slug} className="pick-group">
            <Pick on={on} title={category.description} className="pick-category" onClick={() => setForm((f) => toggleCategory(f, category.slug))}>
              {category.label}
            </Pick>
            {on && (
              <div className="pick-row pick-subs">
                {category.subcategories.map((sub) => {
                  const subOn = form.subcategories.includes(sub.slug)
                  return (
                    <Pick
                      key={sub.slug}
                      on={subOn}
                      small
                      disabled={!subOn && full}
                      title={sub.description}
                      onClick={() => setForm((f) => ({ ...f, subcategories: toggle(f.subcategories, sub.slug) }))}
                    >
                      {sub.label}
                    </Pick>
                  )
                })}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

/** The schools and offices whose events the user wants. */
export function SourcesPicker({ form, setForm }) {
  return (
    <div className="pick-row">
      {SOURCES.map(({ slug, label }) => (
        <Pick key={slug} on={form.sources.includes(slug)} onClick={() => setForm((f) => ({ ...f, sources: toggle(f.sources, slug) }))}>
          {label}
        </Pick>
      ))}
    </div>
  )
}

/** The general tags, by the taxonomy's display groups. */
export function TagsPicker({ form, setForm }) {
  const full = form.tags.length >= LIMITS.tags
  return (
    <div className="pick-groups">
      {TAG_GROUPS.map((group) => (
        <div key={group.slug} className="pick-group">
          <h3 className="pick-heading">{group.label}</h3>
          <div className="pick-row">
            {group.tags.map((tag) => {
              const on = form.tags.includes(tag.slug)
              return (
                <Pick
                  key={tag.slug}
                  on={on}
                  small
                  disabled={!on && full}
                  title={tag.description}
                  onClick={() => setForm((f) => ({ ...f, tags: toggle(f.tags, tag.slug) }))}
                >
                  {tag.label}
                </Pick>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

/** A list field typed as comma-separated text. The input keeps its own text while the
 *  user types, so a trailing comma is not swallowed, and tidies it up on blur. */
function ListInput({ id, value, limit, placeholder, onChange }) {
  const [text, setText] = useState(() => joinList(value))
  return (
    <input
      id={id}
      value={text}
      placeholder={placeholder}
      maxLength={limit * 61}
      onChange={(e) => {
        setText(e.target.value)
        onChange(splitList(e.target.value, limit))
      }}
      onBlur={() => setText(joinList(value))}
    />
  )
}

/** The free-text fields: prose only a model reads, nothing parses it. */
export function WordsFields({ form, setForm }) {
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }))
  return (
    <div className="words">
      <div className="field">
        <label htmlFor="profile-about">About you</label>
        <input
          id="profile-about"
          value={form.about}
          maxLength={LIMITS.about}
          placeholder="Second-year CS master's student, new to Boston."
          onChange={(e) => set('about')(e.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="profile-interests">Interests, separated by commas</label>
        <ListInput id="profile-interests" value={form.interests} limit={LIMITS.interests} placeholder="jazz, ML research talks, startup pitch nights" onChange={set('interests')} />
      </div>
      <div className="field">
        <label htmlFor="profile-looking-for">What you want out of events</label>
        <input
          id="profile-looking-for"
          value={form.looking_for}
          maxLength={LIMITS.looking_for}
          placeholder="Meet people outside my program. Free dinners are a plus."
          onChange={(e) => set('looking_for')(e.target.value)}
        />
      </div>
      <div className="field">
        <label htmlFor="profile-avoid">Things to skip, separated by commas</label>
        <ListInput id="profile-avoid" value={form.avoid} limit={LIMITS.avoid} placeholder="early mornings, events that need registration weeks ahead" onChange={set('avoid')} />
      </div>
      <div className="field">
        <label htmlFor="profile-availability">When you can go</label>
        <input
          id="profile-availability"
          value={form.availability}
          maxLength={LIMITS.availability}
          placeholder="Weekday evenings after 6, most weekends."
          onChange={(e) => set('availability')(e.target.value)}
        />
      </div>
    </div>
  )
}

/** The questions, in order. The wizard shows one at a time; the profile page shows all. */
export const STEPS = [
  { key: 'kinds', title: 'What kinds of events?', hint: 'Pick as many as you like. Picking one shows what is under it.', Fields: KindsPicker },
  { key: 'sources', title: 'Whose events?', hint: 'The schools and offices Yardbird reads. Leave it empty to see them all.', Fields: SourcesPicker },
  { key: 'tags', title: 'The practical bits', hint: 'What makes an event easy to say yes to.', Fields: TagsPicker },
  { key: 'words', title: 'In your own words', hint: 'Optional. A sentence or two helps the recommendations read you better.', Fields: WordsFields },
]
