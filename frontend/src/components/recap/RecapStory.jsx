// The recap as a story: full-screen slides, one finding each, that play by themselves
// (the way Spotify Wrapped and Instagram stories do). A row of bars at the top fills as
// each slide plays; a tap on the right two-thirds goes on, on the left third goes back;
// pressing and holding pauses; the arrow keys and Space work too, and Escape closes it.
// On wide screens it is a phone-shaped card in the middle of the screen with Previous
// and Next beside it; on phones it takes the whole screen.
//
// Which slides there are is recap.js storyScenes (no map without a mapped place, no
// friends slide without a friend there); each slide's words and picture are below, the
// pictures from RecapCharts.jsx and JourneyMap.jsx. Only the slide on screen is mounted,
// so its animations start when it comes up and play again on a revisit.
//
// The slides are always dark (styles/recap.css .recap-story), whatever the theme, like
// the deck's art: each has its own glow of color behind white type.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Modal from '../Modal.jsx'
import Avatar from '../Avatar.jsx'
import BrandMark from '../BrandMark.jsx'
import Thumbnail from '../Thumbnail.jsx'
import { CloseIcon } from '../icons.jsx'
import JourneyMap from './JourneyMap.jsx'
import {
  BadgeGrid, CategoryIcon, CountUp, DotRow, FunnelBars, GoalBar, MonthCalendar, RadialClock, TopicBars, WeekdayBars,
  YearCalendar,
} from './RecapCharts.jsx'
import {
  calendarFacts, changeLine, choosyLine, formatNumber, funnelRows, monthGoal, plural, rankLine, slideMs, storyScenes,
  topicRows,
} from '../../recap.js'
import { whenShort } from '../../format.js'

/** One line of a slide, rising in after the ones before it (--i staggers them). */
function In({ as: Tag = 'div', i = 0, className = '', children }) {
  return (
    <Tag className={`recap-in ${className}`} style={{ '--i': i }}>
      {children}
    </Tag>
  )
}

const so = (period) => (period.complete ? '' : ' so far')

// -- the slides -----------------------------------------------------------------------------

function Cover({ recap }) {
  const { period, totals, persona } = recap
  const facts = [plural(totals.went, 'event'), totals.hours > 0 && plural(totals.hours, 'hour'), totals.places > 0 && plural(totals.places, 'place')]
  return (
    <>
      <span className="recap-cover-bird" aria-hidden="true">{persona.emoji}</span>
      <In i={0} className="recap-kicker recap-brand">
        <BrandMark size={22} />
        Yardbird Recap
      </In>
      <In as="h2" i={1} className="recap-hero recap-hero-xl">
        {period.kind === 'month' ? period.name : 'Your year'}
      </In>
      <In as="p" i={2} className="recap-line recap-line-strong">
        {period.kind === 'month' ? `${period.label.split(' ')[1]}${period.complete ? '' : ', so far'}` : `${period.name}${so(period)}`}
      </In>
      <In as="p" i={3} className="recap-line">
        {totals.went ? facts.filter(Boolean).join(' · ') : 'A quiet one. Here is how to change that.'}
      </In>
      <p className="recap-tap-hint" aria-hidden="true">Tap to start</p>
    </>
  )
}

function Count({ recap, active }) {
  const { period, totals, rank } = recap
  const change = changeLine(recap)
  const ranked = rankLine(rank)
  return (
    <>
      <In i={0} className="recap-kicker">{period.complete ? `In ${period.name} you went to` : `So far in ${period.name} you've been to`}</In>
      <In as="h2" i={1} className="recap-hero recap-hero-number">
        <CountUp value={totals.went} active={active} />
        <span className="recap-hero-unit">{totals.went === 1 ? 'event' : 'events'}</span>
      </In>
      {change && <In as="p" i={2} className="recap-line recap-line-strong">{change}</In>}
      {ranked && <In as="p" i={3} className="recap-chip-line"><span className="recap-glow-chip">{ranked}</span></In>}
      <In i={4}>
        <DotRow count={totals.went} />
      </In>
    </>
  )
}

function Funnel({ recap }) {
  const { totals } = recap
  const choosy = choosyLine(totals)
  return (
    <>
      <In i={0} className="recap-kicker">From your screen to your calendar</In>
      <In as="h2" i={1} className="recap-hero">{choosy ? 'Choosy, in a good way' : 'You knew what you wanted'}</In>
      {choosy && <In as="p" i={2} className="recap-line recap-line-strong">{choosy}</In>}
      <In i={3} className="recap-visual-wide">
        <FunnelBars rows={funnelRows(totals)} />
      </In>
      {totals.turned_down > 0 && (
        <In as="p" i={4} className="recap-line recap-line-small">
          {`You said Not for me ${plural(totals.turned_down, 'time')}. Each one taught your feed something.`}
        </In>
      )}
    </>
  )
}

function Places({ recap, active }) {
  const { totals, home_base: home, farthest, banks, events } = recap
  return (
    <>
      <In i={0} className="recap-kicker">Where you went</In>
      <In as="h2" i={1} className="recap-hero recap-hero-number">
        {totals.km >= 0.5 ? (
          <>
            <CountUp value={totals.km} active={active} />
            <span className="recap-hero-unit">km</span>
          </>
        ) : (
          <>
            {totals.places}
            <span className="recap-hero-unit">{totals.places === 1 ? 'place' : 'places'}</span>
          </>
        )}
      </In>
      <In as="p" i={2} className="recap-line">
        {totals.km >= 0.5 ? `flown from event to event, over ${plural(totals.places, 'place')}` : 'on the map'}
      </In>
      <In i={3} className="recap-map-frame">
        <JourneyMap events={events} play={active} className="recap-map-dark" label={`Map of ${plural(totals.places, 'place')} you went to`} />
      </In>
      <In as="ul" i={4} className="recap-facts">
        {home && <li><strong>Home base</strong>{`${home.name} · ${plural(home.count, 'visit')}`}</li>}
        {farthest && <li><strong>Farthest</strong>{`${farthest.location_name || farthest.title}, ${formatNumber(farthest.km)} km from the Yard`}</li>}
        {banks.length === 2 && <li><strong>Both banks</strong>Cambridge and Allston 🌉</li>}
      </In>
    </>
  )
}

function Topics({ recap }) {
  const { categories, subcategories, keywords, totals } = recap
  const top = categories[0]
  return (
    <>
      <In i={0} className="recap-kicker">What you were into</In>
      <In as="h2" i={1} className="recap-hero recap-hero-topic">
        <CategoryIcon slug={top.slug} size={40} />
        {top.label}
      </In>
      <In as="p" i={2} className="recap-line recap-line-strong">{`${top.count} of your ${plural(totals.went, 'event')}`}</In>
      <In i={3} className="recap-visual-wide">
        <TopicBars rows={topicRows(categories, 4)} total={totals.went} />
      </In>
      {(subcategories.length > 0 || keywords.length > 0) && (
        <In as="ul" i={4} className="recap-tags">
          {subcategories.slice(0, 3).map((s) => <li key={s.slug}>{`${s.label} ×${s.count}`}</li>)}
          {keywords.slice(0, 4).map((k) => <li key={k.slug} className="recap-tag-keyword">{`#${k.label}`}</li>)}
        </In>
      )}
    </>
  )
}

function Rhythm({ recap }) {
  const { rhythm } = recap
  return (
    <>
      <In i={0} className="recap-kicker">When you went</In>
      <In as="h2" i={1} className="recap-hero">{rhythm.label}</In>
      <In as="p" i={2} className="recap-line recap-line-strong">{rhythm.line}</In>
      <In i={3} className="recap-visual-clock">
        <RadialClock hours={rhythm.hours} />
      </In>
      <In i={4} className="recap-visual-week">
        {rhythm.busiest_weekday && <p className="recap-line recap-line-small">{`${rhythm.busiest_weekday}s were your day.`}</p>}
        <WeekdayBars rhythm={rhythm} />
      </In>
    </>
  )
}

function Calendar({ recap, active }) {
  const { period, calendar } = recap
  const facts = calendarFacts(calendar, period.kind).slice(0, 3)
  return (
    <>
      <In i={0} className="recap-kicker">{`${period.name}, day by day`}</In>
      <In as="h2" i={1} className="recap-hero recap-hero-number">
        <CountUp value={calendar.active_days} active={active} />
        <span className="recap-hero-unit">{calendar.active_days === 1 ? 'day out' : 'days out'}</span>
      </In>
      <In i={2} className="recap-visual-wide">
        {period.kind === 'month' ? (
          <MonthCalendar periodKey={period.key} days={calendar.days} />
        ) : (
          <YearCalendar year={Number(period.key)} days={calendar.days} />
        )}
      </In>
      {facts.length > 0 && (
        <In as="ul" i={3} className="recap-facts">
          {facts.map((fact) => <li key={fact}>{fact}</li>)}
        </In>
      )}
    </>
  )
}

function Friends({ recap, active }) {
  const { totals, friends } = recap
  return (
    <>
      <In i={0} className="recap-kicker">Better together</In>
      <In as="h2" i={1} className="recap-hero recap-hero-number">
        <CountUp value={totals.with_friends} active={active} />
        <span className="recap-hero-unit">{totals.with_friends === 1 ? 'event with friends' : 'events with friends'}</span>
      </In>
      <In as="ul" i={2} className="recap-friends">
        {friends.map((f, i) => (
          <li key={f.username} style={{ '--i': i }}>
            <Avatar username={f.username} size={40} />
            <span className="recap-friend-name">{`@${f.username}`}</span>
            <span className="recap-friend-count">{plural(f.count, 'event')}</span>
          </li>
        ))}
      </In>
      <In as="p" i={3} className="recap-line recap-line-small">When a friend says I&apos;ll go, it shows up in your feed.</In>
    </>
  )
}

function Bird({ recap }) {
  const { persona, period } = recap
  return (
    <>
      <In i={0} className="recap-kicker">{`Your ${period.name} bird`}</In>
      <In i={1} className="recap-bird">
        <span aria-hidden="true">{persona.emoji}</span>
      </In>
      <In as="h2" i={2} className="recap-hero">{persona.name}</In>
      <In as="p" i={3} className="recap-line recap-line-strong">{persona.line}</In>
      <In as="p" i={4} className="recap-line recap-line-small">{persona.why}</In>
    </>
  )
}

function Badges({ recap }) {
  const earned = recap.badges.filter((b) => b.earned)
  const close = recap.badges.find((b) => !b.earned)
  return (
    <>
      <In i={0} className="recap-kicker">Badges</In>
      <In as="h2" i={1} className="recap-hero">{earned.length ? `${earned.length} earned` : 'Your first badge is close'}</In>
      <In i={2} className="recap-visual-wide">
        <BadgeGrid badges={recap.badges} limit={9} />
      </In>
      {close && <In as="p" i={3} className="recap-line recap-line-small">{`Next up: ${close.name}, ${close.hint.toLowerCase()}.`}</In>}
    </>
  )
}

function Next({ recap, onPick, onFinish }) {
  const goal = monthGoal(recap)
  const picks = recap.next.picks
  return (
    <>
      <In i={0} className="recap-kicker">Up next</In>
      <In as="h2" i={1} className="recap-hero">
        {goal ? `Beat ${recap.period.name} in ${goal.name}` : recap.totals.went ? 'Keep it going' : 'Your first event is waiting'}
      </In>
      {goal && (
        <In i={2} className="recap-visual-wide">
          <GoalBar goal={goal} />
        </In>
      )}
      {!goal && recap.next.planned > 0 && (
        <In as="p" i={2} className="recap-line recap-line-strong">{`${plural(recap.next.planned, 'event')} on your calendar in the next 30 days.`}</In>
      )}
      {picks.length > 0 && (
        <In as="ul" i={3} className="recap-picks">
          {picks.map((event) => (
            <li key={event.id}>
              <button type="button" className="recap-pick" onClick={() => onPick(event.id)}>
                <Thumbnail event={event} size={48} />
                <span className="recap-pick-text">
                  <span className="recap-pick-when">{whenShort(event)}</span>
                  <span className="recap-pick-title">{event.title}</span>
                </span>
              </button>
            </li>
          ))}
        </In>
      )}
      <In i={4} className="recap-story-actions">
        <button type="button" className="btn btn-primary" onClick={onFinish}>
          See the full report
        </button>
      </In>
    </>
  )
}

const SCENES = {
  cover: { label: 'Cover', render: Cover },
  count: { label: 'Events', render: Count },
  funnel: { label: 'Choices', render: Funnel },
  map: { label: 'Map', render: Places },
  topics: { label: 'Topics', render: Topics },
  rhythm: { label: 'Time of day', render: Rhythm },
  calendar: { label: 'Calendar', render: Calendar },
  friends: { label: 'Friends', render: Friends },
  bird: { label: 'Your bird', render: Bird },
  badges: { label: 'Badges', render: Badges },
  next: { label: 'Up next', render: Next },
}

// -- the player -----------------------------------------------------------------------------

// A press held this long pauses, and its release does not count as a tap.
const HOLD_MS = 220

export default function RecapStory({ recap, open, onClose, onPick, onFinish }) {
  const scenes = useMemo(() => storyScenes(recap), [recap])
  const [index, setIndex] = useState(0)
  const [paused, setPaused] = useState(false)
  const [held, setHeld] = useState(false)
  const fill = useRef(null) // the playing slide's bar, filled frame by frame
  const stopped = useRef(false)
  stopped.current = paused || held
  const hold = useRef({ timer: 0, fired: false })

  const last = scenes.length - 1
  const scene = scenes[index]
  const go = useCallback((to) => setIndex(Math.max(0, Math.min(last, to))), [last])

  // The playing slide's clock: it runs while the story is open, not paused or held, and
  // the tab is visible; at its end the next slide comes up. The last one stays.
  useEffect(() => {
    if (!open || !scene) return undefined
    const duration = slideMs(scene)
    let elapsed = 0
    let before = performance.now()
    let frame = 0
    const tick = (now) => {
      if (!stopped.current && !document.hidden) elapsed += now - before
      before = now
      const share = Math.min(1, elapsed / duration)
      if (fill.current) fill.current.style.transform = `scaleX(${share})`
      if (share >= 1 && index < last) {
        setIndex(index + 1)
        return
      }
      if (share < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [open, scene, index, last])

  // Keys, while open: arrows move, Space pauses (unless a button has focus, which Space
  // presses). Escape is the Modal's.
  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return
      if (e.key === 'ArrowRight') go(index + 1)
      else if (e.key === 'ArrowLeft') go(index - 1)
      else if (e.key === ' ' && !e.target.closest?.('button, a, input')) setPaused((p) => !p)
      else return
      e.preventDefault()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, index, go])

  if (!recap || !scene) return null
  const Scene = SCENES[scene].render

  // Taps on the slide (not on its buttons): the left third goes back, the rest on.
  const onPointerDown = (e) => {
    if (e.target.closest('button, a')) return
    hold.current.fired = false
    clearTimeout(hold.current.timer)
    hold.current.timer = setTimeout(() => {
      hold.current.fired = true
      setHeld(true)
    }, HOLD_MS)
  }
  const endHold = () => {
    clearTimeout(hold.current.timer)
    setHeld(false)
  }
  const onSlideClick = (e) => {
    if (e.target.closest('button, a')) return
    if (hold.current.fired) {
      hold.current.fired = false
      return
    }
    const box = e.currentTarget.getBoundingClientRect()
    go(e.clientX - box.left < box.width / 3 ? index - 1 : index + 1)
  }

  return (
    <Modal open={open} onClose={onClose} label={`Your ${recap.period.label} recap`} variant="fullscreen-mobile" className="recap-story">
      <div className="recap-story-top">
        <div className="recap-segs" aria-hidden="true">
          {scenes.map((key, i) => (
            <span key={key} className="recap-seg">
              <span
                ref={i === index ? fill : null}
                className="recap-seg-fill"
                // The playing slide's bar is filled by the clock above, not by React.
                style={i === index ? undefined : { transform: `scaleX(${i < index ? 1 : 0})` }}
              />
            </span>
          ))}
        </div>
        <div className="recap-story-bar">
          <span className="recap-story-title">{recap.period.label}</span>
          <button
            type="button"
            className="recap-icon-btn"
            onClick={() => setPaused((p) => !p)}
            aria-label={paused ? 'Play' : 'Pause'}
          >
            {paused ? <PlayGlyph /> : <PauseGlyph />}
          </button>
          <button type="button" className="recap-icon-btn" onClick={onClose} aria-label="Close the recap">
            <CloseIcon size={16} />
          </button>
        </div>
      </div>

      <section
        key={scene}
        className={`recap-slide recap-mood-${scene}${held ? ' recap-slide-held' : ''}`}
        aria-roledescription="slide"
        aria-label={`${SCENES[scene].label}, ${index + 1} of ${scenes.length}`}
        onClick={onSlideClick}
        onPointerDown={onPointerDown}
        onPointerUp={endHold}
        onPointerCancel={endHold}
        onPointerLeave={endHold}
      >
        <div className="recap-slide-body">
          <Scene
            recap={recap}
            active={open}
            onPick={onPick}
            onFinish={onFinish}
          />
        </div>
      </section>

      <button
        type="button"
        className="recap-story-nav recap-story-prev"
        onClick={() => go(index - 1)}
        disabled={index === 0}
        aria-label="Previous slide"
      >
        <span aria-hidden="true">‹</span>
      </button>
      <button
        type="button"
        className="recap-story-nav recap-story-next"
        onClick={() => (index === last ? onFinish() : go(index + 1))}
        aria-label={index === last ? 'See the full report' : 'Next slide'}
      >
        <span aria-hidden="true">›</span>
      </button>
    </Modal>
  )
}

function PauseGlyph() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
      <rect x="2.5" y="2" width="3" height="10" rx="1" fill="currentColor" />
      <rect x="8.5" y="2" width="3" height="10" rx="1" fill="currentColor" />
    </svg>
  )
}

function PlayGlyph() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
      <path d="M4 2.2v9.6a.6.6 0 0 0 .9.5l7.4-4.8a.6.6 0 0 0 0-1L4.9 1.7a.6.6 0 0 0-.9.5z" fill="currentColor" />
    </svg>
  )
}
