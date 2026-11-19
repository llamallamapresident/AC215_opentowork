// The questionnaire's pickers, shared by the onboarding wizard (/welcome, one step at a
// time: QUIZ_STEPS) and the profile page (/profile, all at once: PreferencesForm). Each
// takes the form (profile.js emptyProfile's shape) and a setter that accepts an updater
// function, and owns one part of it.
//
// One model everywhere: for each kind of pick there is a "More of" list and a "Less of"
// list of plain on/off chips. A pick that is on in one list shows disabled in the other,
// captioned "In your More of list" (or Less of), so it is never in both: profile.js
// setPick keeps the twins apart, as the backend's 422 requires. "I'm a…" is a single
// choice. A list at its cap (the schema's maxItems) says so, "20 of 20", instead of
// going quietly unresponsive. Every choice has a plain description on screen (cards
// carry theirs; chip groups show the one under the pointer or focus), not only in a
// tooltip that touch screens never see.
import { useId, useRef, useState } from 'react'
import {
  AUDIENCE, CATEGORIES, FORMAT, HURDLES, LIMITS, PERKS, SOURCES, TIMING,
  audienceOf, fieldOf, isFull, otherPicks, pickSide, setAudience, setPick, subcategoryGroups, togglePick,
} from '../profile.js'
import { CalendarIcon, CheckIcon, CloseIcon, MoonIcon, PinIcon, SunIcon } from './icons.jsx'
import Segmented from './Segmented.jsx'
import '../styles/profile.css'

// --- Small pieces -----------------------------------------------------------------------------

const SIDE_WORDS = { more: 'More of', less: 'Less of' }

/** A stroke icon in icons.jsx's style, for the pictures only this form needs. */
function Glyph({ size = 20, children }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  )
}

/** A short horizontal bar: a pick in the Less of list. */
function MinusIcon({ size = 12 }) {
  return (
    <Glyph size={size}>
      <path d="M5 12h14" strokeWidth="2.4" />
    </Glyph>
  )
}

// One picture per category card, drawn to read at a glance: a briefcase, a mortarboard, a
// smile, a palette, a leaf, a house.
const CATEGORY_GLYPHS = {
  career: (
    <>
      <rect x="3" y="7" width="18" height="13" rx="2" />
      <path d="M8 7V5.5A1.5 1.5 0 0 1 9.5 4h5A1.5 1.5 0 0 1 16 5.5V7M3 12.5h18" />
    </>
  ),
  academic: (
    <>
      <path d="M2.5 9 12 4.5 21.5 9 12 13.5Z" />
      <path d="M6.5 11v4.5c0 1.4 2.5 3 5.5 3s5.5-1.6 5.5-3V11M21.5 9v5" />
    </>
  ),
  social: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M8.5 14.5s1.3 1.8 3.5 1.8 3.5-1.8 3.5-1.8M9 9.5h.01M15 9.5h.01" strokeWidth="2.2" />
    </>
  ),
  arts: (
    <>
      <path d="M12 3a9 9 0 0 0 0 18c1.1 0 1.8-.8 1.8-1.7 0-.5-.2-.9-.5-1.2a1.7 1.7 0 0 1 1.3-2.9H16.5A4.5 4.5 0 0 0 21 10.7C21 6.5 17 3 12 3Z" />
      <path d="M7.5 12h.01M9.5 7.8h.01M14.5 7.8h.01" strokeWidth="2.4" />
    </>
  ),
  wellness: (
    <>
      <path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10Z" />
      <path d="M3 21c0-3 1.9-5.4 5.2-6.1" />
    </>
  ),
  community: (
    <>
      <path d="M3.5 10.5 12 3.5l8.5 7V20a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1Z" />
      <path d="M12 17.5s-3-1.8-3-3.8a1.6 1.6 0 0 1 3-.8 1.6 1.6 0 0 1 3 .8c0 2-3 3.8-3 3.8Z" />
    </>
  ),
}

// The few words a category card says under its name. The taxonomy's descriptions are the
// classifier's rules ("The event's main purpose is…"), written for a model, not a person.
const CATEGORY_BLURBS = {
  career: 'Jobs, internships, fellowships, startups',
  academic: 'Talks, seminars, workshops, research',
  social: 'Parties, food, games, clubs',
  arts: 'Exhibitions, film, music, theater',
  wellness: 'Fitness, sports, the outdoors, health',
  community: 'Service, politics, faith, campus life',
}

const TIMING_GLYPHS = {
  morning: (
    <Glyph>
      <path d="M12 3v5M5.6 9.6l1.4 1.4M18.4 9.6 17 11M3 17h2M19 17h2M21 21H3M16 17a4 4 0 0 0-8 0" />
    </Glyph>
  ),
  afternoon: <SunIcon size={20} />,
  evening: <MoonIcon size={20} />,
  weekend: <CalendarIcon size={20} />,
  'in-person': <PinIcon size={20} />,
  virtual: (
    <Glyph>
      <rect x="3" y="4.5" width="18" height="12" rx="2" />
      <path d="M8.5 20h7M12 16.5V20" />
    </Glyph>
  ),
}

/**
 * One choice in a More of or Less of list: a chip that is on or off. `blockedBy` names
 * the other list when the pick is there; then it is disabled and says so on screen.
 * `full` disables an off chip whose list is at its cap. `describedBy` points at the
 * choice's description.
 */
function PickChip({ label, on, side, blockedBy, full, onToggle, describedBy, onHint }) {
  const blocked = Boolean(blockedBy)
  return (
    <button
      type="button"
      className={`chip prof-chip${side === 'less' ? ' prof-chip-less' : ''}${blocked ? ' prof-chip-blocked' : ''}`}
      aria-pressed={on}
      disabled={blocked || (!on && full)}
      aria-describedby={describedBy}
      onClick={onToggle}
      onPointerEnter={onHint}
      onFocus={onHint}
    >
      {on && (side === 'less' ? <MinusIcon size={12} /> : <CheckIcon size={12} />)}
      <span className="prof-chip-text">
        <span>{label}</span>
        {blocked && <span className="prof-chip-caption">In your {SIDE_WORDS[blockedBy]} list</span>}
      </span>
    </button>
  )
}

/** "18 of 20": shown as a list nears its cap, and what to do once it is full. */
export function CapNote({ form, field, noun = 'picks' }) {
  const count = form[field].length
  const limit = LIMITS[field]
  if (count < limit - 3) return null
  return (
    <p className={`prof-cap${count >= limit ? ' prof-cap-full' : ''}`} role="status">
      {count} of {limit} {noun}
      {count >= limit ? ', the most there can be' : ''}
    </p>
  )
}

/**
 * A wrapping row of chips for one side of one kind, with the description of the choice
 * under the pointer or focus shown beneath it (the descriptions also reach screen
 * readers through aria-describedby). `options` are {slug, label, description?}.
 */
function ChipList({ form, setForm, kind, side, options, label, intro }) {
  const id = useId()
  const [hint, setHint] = useState(null)
  const field = fieldOf(kind, side)
  const full = isFull(form, field)
  const described = options.some((option) => option.description)
  const shown = options.find((option) => option.slug === hint)
  // At the cap, the line under the chips says why the rest stopped answering.
  const capped = full && options.some((option) => pickSide(form, kind, option.slug) === null)
  return (
    <div className="prof-chiplist" role="group" aria-label={label}>
      <div className="prof-chips">
        {options.map((option) => {
          const where = pickSide(form, kind, option.slug)
          return (
            <PickChip
              key={option.slug}
              label={option.label}
              side={side}
              on={where === side}
              blockedBy={where && where !== side ? where : null}
              full={full}
              describedBy={option.description ? `${id}-${option.slug}` : undefined}
              onHint={() => setHint(option.slug)}
              onToggle={() => setForm((f) => togglePick(f, kind, option.slug, side))}
            />
          )
        })}
      </div>
      {capped && (
        <p className="prof-hint prof-cap-full" role="status">
          That's the limit for this list. Take one out to add another.
        </p>
      )}
      {described && (
        <>
          <p className="prof-hint" aria-hidden="true" hidden={capped}>
            {shown?.description ? (
              <>
                <strong>{shown.label}:</strong> {shown.description}
              </>
            ) : (
              intro
            )}
          </p>
          {options.map((option) =>
            option.description ? (
              <span key={option.slug} id={`${id}-${option.slug}`} hidden>
                {option.description}
              </span>
            ) : null,
          )}
        </>
      )}
    </div>
  )
}

/** A list heading with its side marked, "More of" or "Less of". */
function SideHeading({ side, children, as: Tag = 'h3' }) {
  return (
    <Tag className="prof-subhead">
      <span className={`prof-side prof-side-${side}`}>{SIDE_WORDS[side]}</span>
      {children}
    </Tag>
  )
}

// --- The pickers ------------------------------------------------------------------------------

/** "I'm a…": one audience tag, or none. A radio group (arrow keys move the choice); a
 *  tap on the chosen answer clears it, since nobody has to say. */
export function AudiencePicker({ form, setForm, headingId }) {
  const chosen = audienceOf(form)
  const buttons = useRef([])
  const fullTags = isFull(form, 'tags') && !chosen
  const enabled = AUDIENCE.map((option, i) => (form.less_tags.includes(option.slug) || fullTags ? -1 : i)).filter((i) => i >= 0)
  const chosenIndex = AUDIENCE.findIndex((option) => option.slug === chosen)
  const tabStop = chosenIndex >= 0 ? chosenIndex : enabled[0]

  function choose(i) {
    buttons.current[i]?.focus()
    setForm((f) => setAudience(f, AUDIENCE[i].slug))
  }

  function onKeyDown(e) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]
    if (!step || enabled.length === 0) return
    e.preventDefault()
    const at = enabled.indexOf(chosenIndex >= 0 ? chosenIndex : tabStop)
    choose(enabled[(at + step + enabled.length) % enabled.length])
  }

  return (
    <div className="prof-audience" role="radiogroup" aria-labelledby={headingId} onKeyDown={onKeyDown}>
      {AUDIENCE.map((option, i) => {
        const on = option.slug === chosen
        const blocked = form.less_tags.includes(option.slug)
        return (
          <button
            key={option.slug}
            ref={(el) => {
              buttons.current[i] = el
            }}
            type="button"
            role="radio"
            aria-checked={on}
            className={`chip prof-chip prof-radio${blocked ? ' prof-chip-blocked' : ''}`}
            disabled={blocked || (!on && fullTags)}
            tabIndex={i === tabStop ? 0 : -1}
            onClick={() => (on ? setForm((f) => setAudience(f, null)) : choose(i))}
          >
            <span className="prof-radio-dot" aria-hidden="true" />
            <span className="prof-chip-text">
              <span>{option.label}</span>
              {blocked && <span className="prof-chip-caption">In your Less of list</span>}
            </span>
          </button>
        )
      })}
    </div>
  )
}

/** The six categories as cards, each with its picture, name and what it covers. A tap
 *  puts it in More of, which also opens its subcategories (SubcategoryGroups). On a
 *  phone those open below all six cards, out of sight, so a picked card says where its
 *  choices went instead of repeating what it covers. */
export function CategoryCards({ form, setForm }) {
  const full = isFull(form, 'categories')
  return (
    <div className="prof-cards prof-cards-categories" role="group" aria-label="Kinds of events">
      {CATEGORIES.map((category) => {
        const where = pickSide(form, 'categories', category.slug)
        const on = where === 'more'
        const blocked = where === 'less'
        return (
          <button
            key={category.slug}
            type="button"
            className={`prof-card prof-card-cat prof-cat-${category.slug}${on ? ' on' : ''}${blocked ? ' prof-card-blocked' : ''}`}
            aria-pressed={on}
            disabled={blocked || (!on && full)}
            onClick={() => setForm((f) => togglePick(f, 'categories', category.slug, 'more'))}
          >
            <span className="prof-card-icon">
              <Glyph size={22}>{CATEGORY_GLYPHS[category.slug]}</Glyph>
            </span>
            <span className="prof-card-body">
              <span className="prof-card-title">{category.label}</span>
              <span className={`prof-card-desc${on ? ' prof-card-next' : ''}`}>
                {blocked ? 'In your Less of list' : on ? <>More specific picks below <span aria-hidden="true">↓</span></> : CATEGORY_BLURBS[category.slug]}
              </span>
            </span>
            <span className="prof-card-check" aria-hidden="true">
              {on && <CheckIcon size={14} />}
            </span>
          </button>
        )
      })}
    </div>
  )
}

/** The six categories as chips on one side: Less of in the quiz, both sides on /profile. */
export function CategoryChips({ form, setForm, side }) {
  const options = CATEGORIES.map((category) => ({ slug: category.slug, label: category.label, description: CATEGORY_BLURBS[category.slug] }))
  return (
    <ChipList
      form={form}
      setForm={setForm}
      kind="categories"
      side={side}
      options={options}
      label={`${SIDE_WORDS[side]}: kinds of events`}
      intro={side === 'less' ? "Tap any you'd rather see less of." : 'Each one opens up more specific choices.'}
    />
  )
}

/** The subcategories, one group per picked category (and per category that already
 *  holds a pick of this side, so no saved pick is out of sight). More of: "Arts &
 *  Culture"; Less of: "Within Arts & Culture, skip…". */
export function SubcategoryGroups({ form, setForm, side, empty = null, headingLevel = 3 }) {
  const Heading = `h${headingLevel}`
  const groups = subcategoryGroups(form, side)
  if (groups.length === 0) return empty
  return (
    <div className="prof-subgroups">
      {groups.map((category) => (
        <section key={category.slug} className={`prof-subgroup prof-cat-${category.slug}`}>
          <Heading className="prof-subgroup-title">
            <span className="prof-dot" aria-hidden="true" />
            {side === 'less' ? `Within ${category.label}, skip…` : category.label}
          </Heading>
          <ChipList
            form={form}
            setForm={setForm}
            kind="subcategories"
            side={side}
            options={category.subcategories}
            label={side === 'less' ? `Within ${category.label}, skip` : `${category.label}: more specific`}
            intro={side === 'less' ? "Tap any you'd rather see less of." : 'Pick any that fit.'}
          />
        </section>
      ))}
      <CapNote form={form} field={fieldOf('subcategories', side)} noun="specific picks" />
    </div>
  )
}

/** General tags as cards with a picture: when (Mornings…Weekends) and how (In person,
 *  Online). Quiz step 2, More of only. */
export function TagCards({ form, setForm, options, label }) {
  const full = isFull(form, 'tags')
  return (
    <div className="prof-cards prof-cards-tags" role="group" aria-label={label}>
      {options.map((option) => {
        const where = pickSide(form, 'tags', option.slug)
        const on = where === 'more'
        const blocked = where === 'less'
        return (
          <button
            key={option.slug}
            type="button"
            className={`prof-card prof-card-tag${on ? ' on' : ''}${blocked ? ' prof-card-blocked' : ''}`}
            aria-pressed={on}
            disabled={blocked || (!on && full)}
            onClick={() => setForm((f) => togglePick(f, 'tags', option.slug, 'more'))}
          >
            <span className="prof-card-icon">{TIMING_GLYPHS[option.slug]}</span>
            <span className="prof-card-body">
              <span className="prof-card-title">{option.label}</span>
              <span className="prof-card-desc">{blocked ? 'In your Less of list' : option.description}</span>
            </span>
            <span className="prof-card-check" aria-hidden="true">
              {on && <CheckIcon size={14} />}
            </span>
          </button>
        )
      })}
    </div>
  )
}

/** General tags as chips on one side. */
export function TagChips({ form, setForm, side, options, label }) {
  const intro = side === 'less' ? "Tap any you'd rather see less of." : 'Tap any that suit you.'
  return <ChipList form={form} setForm={setForm} kind="tags" side={side} options={options} label={label} intro={intro} />
}

/** The schools and offices, as chips on one side. */
export function SourceChips({ form, setForm, side }) {
  return (
    <>
      <ChipList form={form} setForm={setForm} kind="sources" side={side} options={SOURCES} label={`${SIDE_WORDS[side]}: organizers`} />
      <CapNote form={form} field={fieldOf('sources', side)} noun="organizers" />
    </>
  )
}

/** Picks a saved profile holds that no picker here offers (profile.js otherPicks), each
 *  with a button that takes it out. Nothing without one. */
export function OtherPicks({ form, setForm }) {
  const picks = otherPicks(form)
  if (picks.length === 0) return null
  return (
    <section className="prof-pref">
      <h3 className="prof-pref-title">Also in your profile</h3>
      <p className="prof-note">Picks from earlier that these questions no longer ask about. They still count; take out any you don't want.</p>
      <ul className="prof-chips prof-others">
        {picks.map(({ kind, side, slug, label }) => (
          <li key={`${side}-${kind}-${slug}`}>
            <button
              type="button"
              className={`chip prof-chip prof-other${side === 'less' ? ' prof-chip-less' : ''}`}
              aria-label={`Take ${label} out of your ${SIDE_WORDS[side]} list`}
              title="Take it out"
              onClick={() => setForm((f) => setPick(f, kind, slug, null))}
            >
              <span className={`prof-side prof-side-${side}`} aria-hidden="true">
                {SIDE_WORDS[side]}
              </span>
              {label}
              <CloseIcon size={12} />
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

// --- The quiz, one step at a time -------------------------------------------------------------

function InterestsStep({ form, setForm }) {
  const audienceId = useId()
  return (
    <>
      <div className="prof-block">
        <h2 className="prof-subhead" id={audienceId}>
          I'm a… <span className="prof-optional">optional</span>
        </h2>
        <AudiencePicker form={form} setForm={setForm} headingId={audienceId} />
      </div>
      <div className="prof-block">
        <h2 className="prof-subhead">Kinds of events</h2>
        <CategoryCards form={form} setForm={setForm} />
        <SubcategoryGroups form={form} setForm={setForm} side="more" />
      </div>
    </>
  )
}

function TimingStep({ form, setForm }) {
  return (
    <>
      <div className="prof-block">
        <h2 className="prof-subhead">When</h2>
        <TagCards form={form} setForm={setForm} options={TIMING} label="When" />
      </div>
      <div className="prof-block">
        <h2 className="prof-subhead">How</h2>
        <TagCards form={form} setForm={setForm} options={FORMAT} label="How" />
      </div>
    </>
  )
}

function SkipStep({ form, setForm }) {
  return (
    <>
      <div className="prof-block">
        <SideHeading side="less" as="h2">
          Kinds of events
        </SideHeading>
        <CategoryChips form={form} setForm={setForm} side="less" />
        <SubcategoryGroups form={form} setForm={setForm} side="less" />
      </div>
      <div className="prof-block">
        <SideHeading side="less" as="h2">
          Hassles
        </SideHeading>
        <TagChips form={form} setForm={setForm} side="less" options={HURDLES} label="Less of: hassles" />
      </div>
    </>
  )
}

function SourcesStep({ form, setForm }) {
  return (
    <>
      <div className="prof-block">
        <SideHeading side="more" as="h2">
          Organizers
        </SideHeading>
        <SourceChips form={form} setForm={setForm} side="more" />
      </div>
      <div className="prof-block">
        <SideHeading side="less" as="h2">
          Organizers
        </SideHeading>
        <SourceChips form={form} setForm={setForm} side="less" />
      </div>
    </>
  )
}

/** The quiz's questions, in order. The wizard shows one at a time. */
export const QUIZ_STEPS = [
  { key: 'interests', title: 'What are you into?', hint: 'Pick as many as you like. Each kind opens up more specific choices.', Fields: InterestsStep },
  { key: 'timing', title: 'When do you like to go?', hint: "Pick any that suit you, and we'll lean your feed toward them.", Fields: TimingStep },
  { key: 'skip', title: "Anything you'd rather skip?", hint: "We'll show these less often. Nothing is hidden.", Fields: SkipStep },
  { key: 'sources', title: 'Whose events?', hint: "Picks boost these in your feed; they don't hide others.", Fields: SourcesStep },
]

// --- The profile page: everything at once -----------------------------------------------------

/** One part of the profile page's preferences: a titled card. */
function PrefGroup({ title, hint, children }) {
  return (
    <section className="prof-pref">
      <h3 className="prof-pref-title">{title}</h3>
      {hint && <p className="prof-note">{hint}</p>}
      {children}
    </section>
  )
}

/**
 * A kind's More of list and its Less of twin: side by side on a wide screen; on a narrow
 * one, one at a time behind a More of | Less of switch that counts each side's picks,
 * so a phone does not scroll past every choice twice. Both lists stay mounted, so a pick
 * on one side still shows as taken ("In your More of list") on the other.
 */
function Twin({ label, counts, more, less }) {
  const [side, setSide] = useState('more')
  const words = (s) => `${SIDE_WORDS[s]}${counts[s] ? ` · ${counts[s]}` : ''}`
  return (
    <div className="prof-twin" data-side={side}>
      <Segmented
        className="prof-twin-switch"
        ariaLabel={`${label}: which list`}
        value={side}
        onChange={setSide}
        options={[
          { value: 'more', label: words('more') },
          { value: 'less', label: words('less') },
        ]}
      />
      <div className="prof-block prof-twin-more">
        <SideHeading side="more" as="h4" />
        {more}
      </div>
      <div className="prof-block prof-twin-less">
        <SideHeading side="less" as="h4" />
        {less}
      </div>
    </div>
  )
}

/** How many of a side's picks a list shows: the slugs of `field` among `offered`. */
const countIn = (form, field, offered) => form[field].filter((slug) => offered.includes(slug)).length

/** The same questions as the quiz, on one page, with both lists for every kind. */
export function PreferencesForm({ form, setForm }) {
  const audienceId = useId()
  const whenOptions = [...TIMING, ...FORMAT]
  const whenMore = [...whenOptions, ...PERKS]
  const whenLess = [...whenOptions, ...HURDLES]
  const slugs = (options) => options.map((option) => option.slug)
  const categories = slugs(CATEGORIES)
  const subcategories = CATEGORIES.flatMap((category) => slugs(category.subcategories))
  const kindCount = (side) =>
    countIn(form, fieldOf('categories', side), categories) + countIn(form, fieldOf('subcategories', side), subcategories)
  return (
    <div className="prof-prefs">
      <PrefGroup title="About you">
        <p className="prof-subhead" id={audienceId}>
          I'm a…
        </p>
        <AudiencePicker form={form} setForm={setForm} headingId={audienceId} />
      </PrefGroup>

      <PrefGroup title="Kinds of events" hint="Picking a kind opens up more specific choices under it.">
        <Twin
          label="Kinds of events"
          counts={{ more: kindCount('more'), less: kindCount('less') }}
          more={
            <>
              <CategoryChips form={form} setForm={setForm} side="more" />
              <SubcategoryGroups form={form} setForm={setForm} side="more" headingLevel={5} />
            </>
          }
          less={
            <>
              <CategoryChips form={form} setForm={setForm} side="less" />
              <SubcategoryGroups
                form={form}
                setForm={setForm}
                side="less"
                headingLevel={5}
                empty={<p className="prof-note prof-note-quiet">Pick a kind under More of to skip parts of it here.</p>}
              />
            </>
          }
        />
      </PrefGroup>

      <PrefGroup title="When and how">
        <Twin
          label="When and how"
          counts={{ more: countIn(form, 'tags', slugs(whenMore)), less: countIn(form, 'less_tags', slugs(whenLess)) }}
          more={<TagChips form={form} setForm={setForm} side="more" options={whenMore} label="More of: when and how" />}
          less={<TagChips form={form} setForm={setForm} side="less" options={whenLess} label="Less of: when and how" />}
        />
        <CapNote form={form} field="tags" />
        <CapNote form={form} field="less_tags" />
      </PrefGroup>

      <PrefGroup title="Organizers" hint="Picks boost these in your feed; they don't hide others.">
        <Twin
          label="Organizers"
          counts={{ more: countIn(form, 'sources', slugs(SOURCES)), less: countIn(form, 'less_sources', slugs(SOURCES)) }}
          more={<SourceChips form={form} setForm={setForm} side="more" />}
          less={<SourceChips form={form} setForm={setForm} side="less" />}
        />
      </PrefGroup>

      <OtherPicks form={form} setForm={setForm} />
    </div>
  )
}
