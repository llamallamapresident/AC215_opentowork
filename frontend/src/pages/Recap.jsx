// Recap (/recap): the user's month on Yardbird, told from the events they said I'll go
// to (GET /me/recap, backend/app/recap.py). Last month by default, ready on the 1st;
// ?period=YYYY-MM picks another month and ?period=YYYY a whole year, from the picker.
//
// Two ways to see it:
// - the story (components/recap/RecapStory.jsx): full-screen slides that play by
//   themselves, Wrapped-style, one finding each. "Play your story" opens it; ?play=1
//   opens it on arrival (the link Saved's "recap is ready" note uses);
// - the report below it: the same findings as cards to scroll and come back to, with the
//   map's pins named on hover, every badge and every event.
//
// Both end on what comes next, which is the point of a recap: beat this month (a goal of
// one more event than last month, with the plans already made), and three picks from the
// feed's own ranking that open the event panel (?event=), where I'll go is one tap.
// Nothing here sends implicit signals: a recap is a look back, not the feed.
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '../api.js'
import BrandMark from '../components/BrandMark.jsx'
import EventPanel, { useOpenEvent } from '../components/EventPanel.jsx'
import Thumbnail from '../components/Thumbnail.jsx'
import Avatar from '../components/Avatar.jsx'
import JourneyMap from '../components/recap/JourneyMap.jsx'
import RecapStory from '../components/recap/RecapStory.jsx'
import {
  BadgeGrid, CategoryIcon, CountUp, FunnelBars, GoalBar, MonthCalendar, RadialClock, TopicBars, WeekdayBars,
  YearCalendar,
} from '../components/recap/RecapCharts.jsx'
import {
  calendarFacts, changeLine, choosyLine, formatNumber, funnelRows, lastMonthKey, markSeen, monthGoal, pastWhen,
  periodOptions, plural, rankLine, topicRows,
} from '../recap.js'
import { categoryLabel, whenShort } from '../format.js'
import '../styles/recap.css'

/** Words for a recap that did not load. A period that does not exist (or has not
 *  started) is the backend's 422; the rest are api.js's own words. */
function recapError(err) {
  if (err?.status === 422) return { title: "That period isn't available.", detail: 'Pick a month from the list, or go back to your latest recap.', reset: true }
  return { title: "We couldn't load your recap.", detail: err?.message ?? 'Try again in a moment.', reset: false }
}

// -- the top --------------------------------------------------------------------------------

function PeriodPicker({ periods, value, onChange }) {
  const options = periodOptions(periods)
  const months = options.filter((o) => o.kind === 'month')
  const years = options.filter((o) => o.kind === 'year')
  return (
    <label className="recap-picker">
      <span className="sr-only">Show the recap for</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <optgroup label="Months">
          {months.map((o) => <option key={o.value} value={o.value}>{`${o.label} · ${o.detail}`}</option>)}
        </optgroup>
        <optgroup label="Years">
          {years.map((o) => <option key={o.value} value={o.value}>{`${o.label} · ${o.detail}`}</option>)}
        </optgroup>
      </select>
    </label>
  )
}

// An empty period, worded by whether it is over: "No events in October", but "No events yet
// in December" while December is still running.
const noEvents = (period) => `No events ${period.complete ? 'in' : 'yet in'} ${period.name}`

function Hero({ recap, onPlay }) {
  const { period, totals, persona } = recap
  const stats = [plural(totals.went, 'event'), totals.hours > 0 && plural(totals.hours, 'hour'), totals.places > 0 && plural(totals.places, 'place')]
  return (
    <section className="recap-hero-card" aria-labelledby="recap-hero-title">
      <div className="recap-hero-text">
        <p className="recap-kicker recap-brand">
          <BrandMark size={20} />
          Yardbird Recap
          {!period.complete && <span className="recap-sofar">So far</span>}
        </p>
        <h2 id="recap-hero-title" className="recap-hero-period">
          {period.kind === 'month' ? period.name : `Your ${period.name}`}
          {period.kind === 'month' && <span className="recap-hero-year">{period.label.split(' ')[1]}</span>}
        </h2>
        <p className="recap-hero-stats">{totals.went ? stats.filter(Boolean).join(' · ') : `${noEvents(period)}.`}</p>
        <button type="button" className="btn recap-play" onClick={onPlay}>
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
            <path d="M4 2.2v9.6a.6.6 0 0 0 .9.5l7.4-4.8a.6.6 0 0 0 0-1L4.9 1.7a.6.6 0 0 0-.9.5z" fill="currentColor" />
          </svg>
          Play your story
        </button>
        {!period.complete && period.kind === 'month' && (
          <p className="recap-hero-note">{`Still going: your full ${period.name} recap is ready on the 1st.`}</p>
        )}
      </div>
      <div className="recap-hero-bird" aria-hidden="true">
        <span className="recap-hero-emoji">{persona.emoji}</span>
        <span className="recap-hero-bird-name">{persona.name}</span>
      </div>
    </section>
  )
}

// -- the report -----------------------------------------------------------------------------

function Card({ title, wide = false, className = '', children, action }) {
  const id = `recap-${title.toLowerCase().replace(/[^a-z]+/g, '-')}`
  return (
    <section className={`recap-card${wide ? ' recap-card-wide' : ''}${className ? ` ${className}` : ''}`} aria-labelledby={id}>
      <div className="recap-card-head">
        <h2 id={id}>{title}</h2>
        {action}
      </div>
      {children}
    </section>
  )
}

function Numbers({ recap }) {
  const { totals, rank } = recap
  const change = changeLine(recap)
  const ranked = rankLine(rank)
  const tiles = [
    { key: 'went', value: totals.went, label: totals.went === 1 ? 'event' : 'events', note: change },
    { key: 'hours', value: totals.hours, label: totals.hours === 1 ? 'hour at events' : 'hours at events' },
    { key: 'places', value: totals.places, label: totals.places === 1 ? 'place' : 'places', note: totals.km >= 0.5 ? `${formatNumber(totals.km)} km between them` : null },
    { key: 'schools', value: totals.schools, label: totals.schools === 1 ? 'school or center' : 'schools and centers' },
  ]
  return (
    <section className="recap-numbers" aria-label="Your numbers">
      {tiles.map((tile) => (
        <div key={tile.key} className="recap-stat">
          <span className="recap-stat-value"><CountUp value={tile.value} /></span>
          <span className="recap-stat-label">{tile.label}</span>
          {tile.note && <span className="recap-stat-note">{tile.note}</span>}
        </div>
      ))}
      {ranked && <p className="recap-rank">{ranked}</p>}
    </section>
  )
}

function MapCard({ recap }) {
  const { totals, home_base: home, farthest, banks, events } = recap
  const [replay, setReplay] = useState(0)
  const unmapped = events.length - events.filter((e) => Number.isFinite(e.location_lat)).length
  return (
    <Card
      title="Where you went"
      wide
      action={
        <button type="button" className="btn btn-ghost recap-replay" onClick={() => setReplay((n) => n + 1)}>
          Replay
        </button>
      }
    >
      <div className="recap-map-layout">
        <JourneyMap
          events={events}
          interactive
          replayKey={replay}
          className="recap-map-card"
          label={`Map of ${plural(totals.places, 'place')} you went to, joined in the order you went`}
        />
        <ul className="recap-facts recap-facts-card">
          <li><strong>{plural(totals.places, 'place')}</strong>{totals.km >= 0.5 ? `${formatNumber(totals.km)} km from event to event` : 'all close together'}</li>
          {home && <li><strong>Home base</strong>{`${home.name} · ${plural(home.count, 'visit')}`}</li>}
          {farthest && <li><strong>Farthest</strong>{`${farthest.location_name || farthest.title}, ${formatNumber(farthest.km)} km from the Yard`}</li>}
          {banks.length === 2 && <li><strong>Both banks</strong>Cambridge and Allston</li>}
          {unmapped > 0 && <li className="recap-muted">{`${plural(unmapped, 'event')} had no place to pin (online, or not found on the map).`}</li>}
        </ul>
      </div>
    </Card>
  )
}

function TopicsCard({ recap }) {
  const { categories, subcategories, keywords, sources, totals } = recap
  const hosts = sources.filter((s) => !s.aggregator)
  return (
    <Card title="What you were into">
      <TopicBars rows={topicRows(categories, 6)} total={totals.went} />
      {subcategories.length > 0 && (
        <ul className="recap-tags recap-tags-card" aria-label="Kinds of events">
          {subcategories.map((s) => <li key={s.slug}>{`${s.label} ×${s.count}`}</li>)}
        </ul>
      )}
      {keywords.length > 0 && (
        <ul className="recap-tags recap-tags-card" aria-label="Topics">
          {keywords.map((k) => <li key={k.slug} className="recap-tag-keyword">{`#${k.label}`}</li>)}
        </ul>
      )}
      {hosts.length > 0 && (
        <p className="recap-muted recap-hosts">
          {`Hosted by ${hosts.slice(0, 4).map((s) => s.label).join(', ')}${hosts.length > 4 ? ` and ${hosts.length - 4} more` : ''}.`}
        </p>
      )}
    </Card>
  )
}

function RhythmCard({ recap }) {
  const { rhythm } = recap
  if (!rhythm.timed) {
    return (
      <Card title="When you went">
        <p className="recap-muted">Every event you went to ran all day, so there is no clock to draw.</p>
        <WeekdayBars rhythm={rhythm} />
      </Card>
    )
  }
  return (
    <Card title="When you went">
      <p className="recap-card-lead">
        <strong>{rhythm.label}.</strong> {rhythm.line}
      </p>
      <div className="recap-rhythm">
        <RadialClock hours={rhythm.hours} />
        <div className="recap-rhythm-week">
          {rhythm.busiest_weekday && <p className="recap-muted">{`${rhythm.busiest_weekday}s were your day.`}</p>}
          <WeekdayBars rhythm={rhythm} />
        </div>
      </div>
    </Card>
  )
}

function CalendarCard({ recap }) {
  const { period, calendar } = recap
  const facts = calendarFacts(calendar, period.kind)
  return (
    <Card title="Day by day" wide={period.kind === 'year'}>
      <p className="recap-card-lead">
        <strong>{plural(calendar.active_days, 'day')} out</strong>
        {` in ${period.name}.`}
      </p>
      {period.kind === 'month' ? (
        <MonthCalendar periodKey={period.key} days={calendar.days} />
      ) : (
        <YearCalendar year={Number(period.key)} days={calendar.days} />
      )}
      {facts.length > 0 && (
        <ul className="recap-facts recap-facts-card">
          {facts.map((fact) => <li key={fact}>{fact}</li>)}
        </ul>
      )}
    </Card>
  )
}

function BirdCard({ recap }) {
  const { persona, period } = recap
  return (
    <Card title={`Your ${period.name} bird`} className="recap-bird-card">
      <div className="recap-bird-row">
        <span className="recap-bird-emoji" aria-hidden="true">{persona.emoji}</span>
        <div>
          <p className="recap-bird-name">{persona.name}</p>
          <p>{persona.line}</p>
          <p className="recap-muted">{persona.why}</p>
        </div>
      </div>
    </Card>
  )
}

function FriendsCard({ recap }) {
  const { friends, totals } = recap
  if (!friends.length) {
    return (
      <Card title="Better together">
        <p className="recap-card-lead">No friends at your events this time.</p>
        <p className="recap-muted">When a friend says I&apos;ll go, it shows up in your feed, and you get a reason to go.</p>
        <Link className="btn" to="/social?tab=friends">Find friends</Link>
      </Card>
    )
  }
  return (
    <Card title="Better together">
      <p className="recap-card-lead"><strong>{plural(totals.with_friends, 'event')}</strong> with friends.</p>
      <ul className="recap-friends recap-friends-card">
        {friends.map((f) => (
          <li key={f.username}>
            <Avatar username={f.username} size={34} />
            <span className="recap-friend-name">{`@${f.username}`}</span>
            <span className="recap-friend-count">{plural(f.count, 'event')} together</span>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function ChoicesCard({ recap }) {
  const { totals } = recap
  const choosy = choosyLine(totals)
  return (
    <Card title="From your screen to your calendar">
      {choosy && <p className="recap-card-lead">{choosy}</p>}
      <FunnelBars rows={funnelRows(totals)} />
      <p className="recap-muted">
        {`${plural(totals.eyed, 'event')} you had your eye on came and went.`}
        {totals.turned_down > 0 && ` You said Not for me ${plural(totals.turned_down, 'time')}; each one taught your feed something.`}
      </p>
    </Card>
  )
}

function BadgesCard({ recap }) {
  const earned = recap.badges.filter((b) => b.earned).length
  return (
    <Card title="Badges" wide>
      <p className="recap-card-lead">
        <strong>{`${earned} of ${recap.badges.length}`}</strong>
        {` earned ${recap.period.complete ? 'in' : 'so far in'} ${recap.period.name}.`}
        {recap.period.kind === 'month' && ' Each one starts over on the 1st.'}
      </p>
      <BadgeGrid badges={recap.badges} />
    </Card>
  )
}

function EventsCard({ recap }) {
  return (
    <Card title={`Every event you went to (${recap.events.length})`} wide>
      <ol className="recap-events">
        {recap.events.map((event) => (
          <li key={event.id}>
            <span className="recap-event-when">{pastWhen(event)}</span>
            <span className="recap-event-main">
              {event.source_url ? (
                <a href={event.source_url} target="_blank" rel="noreferrer" className="recap-event-title">{event.title}</a>
              ) : (
                <span className="recap-event-title">{event.title}</span>
              )}
              <span className="recap-event-meta">
                <span className={`recap-event-cat recap-dot-${event.category}`}>
                  <CategoryIcon slug={event.category} size={13} />
                  {event.category_label || categoryLabel(event.category)}
                </span>
                {event.location_name && <span>{event.location_name}</span>}
                {event.friends.length > 0 && <span>{`with ${event.friends.map((f) => `@${f}`).join(', ')}`}</span>}
              </span>
            </span>
          </li>
        ))}
      </ol>
    </Card>
  )
}

function NextCard({ recap, eventHref }) {
  const goal = monthGoal(recap)
  const { picks, planned } = recap.next
  const title = goal ? `Beat ${recap.period.name} in ${goal.name}` : 'Up next'
  return (
    <Card title={title} wide className="recap-next-card">
      {goal && <GoalBar goal={goal} />}
      {!goal && planned > 0 && <p className="recap-card-lead">{`${plural(planned, 'event')} on your calendar in the next 30 days.`}</p>}
      {picks.length > 0 ? (
        <>
          <p className="recap-muted">Picked for you from the next three weeks, the way your feed ranks them.</p>
          <ul className="recap-next-picks">
            {picks.map((event) => (
              <li key={event.id}>
                <Link to={eventHref(event.id)} className="recap-next-pick" preventScrollReset>
                  <Thumbnail event={event} size={64} />
                  <span className="recap-pick-text">
                    <span className="recap-pick-when">{whenShort(event)}</span>
                    <span className="recap-pick-title">{event.title}</span>
                    {event.location_name && <span className="recap-pick-place">{event.location_name}</span>}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="recap-muted">Nothing new to suggest right now. Discover has the whole feed.</p>
      )}
      <Link to="/" className="btn">Browse Discover</Link>
    </Card>
  )
}

function Skeleton() {
  return (
    <div className="recap-skeleton" aria-hidden="true">
      <div className="recap-skel recap-skel-hero" />
      <div className="recap-skel-row">
        <div className="recap-skel" />
        <div className="recap-skel" />
      </div>
    </div>
  )
}

// -- the page -------------------------------------------------------------------------------

export default function Recap() {
  const [params, setParams] = useSearchParams()
  const period = params.get('period')
  const [loaded, setLoaded] = useState(null) // { period, recap }: the last answer, and what it was for
  const [error, setError] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [story, setStory] = useState(() => ({ open: params.get('play') === '1', run: 1 }))
  const reportRef = useRef(null)

  useEffect(() => {
    let live = true
    setError(null)
    api.getRecap(period ?? undefined).then(
      (recap) => live && setLoaded({ period, recap }),
      (err) => live && setError(err),
    )
    return () => {
      live = false
    }
  }, [period, attempt])

  const recap = loaded?.recap ?? null
  const stale = loaded !== null && loaded.period !== period // a new period is on its way

  // Opening last month's recap retires Saved's "ready" note.
  useEffect(() => {
    if (recap && recap.period.key === lastMonthKey()) markSeen(recap.period.key)
  }, [recap])

  const panel = useOpenEvent(recap?.next.picks)

  function setParam(name, value) {
    setParams(
      (next) => {
        if (value === null) next.delete(name)
        else next.set(name, value)
        return next
      },
      { replace: name !== 'period' },
    )
  }

  const openStory = () => setStory((s) => ({ open: true, run: s.run + 1 }))
  const closeStory = () => {
    setStory((s) => ({ ...s, open: false }))
    if (params.has('play')) setParam('play', null)
  }
  const eventHref = (id) => {
    const next = new URLSearchParams(params)
    next.delete('play')
    next.set('event', String(id))
    return `?${next}`
  }

  // A pick replaced after a decision in the panel (null: it no longer belongs).
  function replacePick(id, changed) {
    setLoaded((current) => {
      if (!current) return current
      const picks = current.recap.next.picks
        .map((p) => (p.id === id ? changed : p))
        .filter(Boolean)
      return { ...current, recap: { ...current.recap, next: { ...current.recap.next, picks } } }
    })
  }

  const failure = error ? recapError(error) : null

  return (
    <div className="recap-page">
      <div className="page-head recap-head">
        {/* Named, and its text fixed for the page, so changing pages slides titles cleanly. */}
        <div style={{ viewTransitionName: 'page-title-recap', viewTransitionClass: 'page-title' }}>
          <h1>Recap</h1>
          <p className="subtitle">Your events, months and years on Yardbird.</p>
        </div>
        {recap && <PeriodPicker periods={recap.periods} value={recap.period.key} onChange={(key) => setParam('period', key)} />}
      </div>

      {failure && (
        <div className="recap-card recap-error" role="alert">
          <h2>{failure.title}</h2>
          <p className="recap-muted">{failure.detail}</p>
          {failure.reset ? (
            <button type="button" className="btn" onClick={() => setParam('period', null)}>Show my latest recap</button>
          ) : (
            <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
          )}
        </div>
      )}

      {!failure && !recap && (
        <>
          <p className="sr-only" role="status">Loading your recap…</p>
          <Skeleton />
        </>
      )}

      {recap && (
        <div className={`recap-body${stale && !failure ? ' recap-body-stale' : ''}`} aria-busy={stale}>
          <Hero recap={recap} onPlay={openStory} />
          <div className="recap-report" ref={reportRef}>
            {recap.totals.went > 0 ? (
              <>
                <Numbers recap={recap} />
                <div className="recap-grid">
                  {recap.places.length > 0 && <MapCard recap={recap} />}
                  <TopicsCard recap={recap} />
                  <RhythmCard recap={recap} />
                  <CalendarCard recap={recap} />
                  <BirdCard recap={recap} />
                  <FriendsCard recap={recap} />
                  <ChoicesCard recap={recap} />
                  <BadgesCard recap={recap} />
                  <EventsCard recap={recap} />
                  <NextCard recap={recap} eventHref={eventHref} />
                </div>
              </>
            ) : (
              <div className="recap-grid">
                <Card title={noEvents(recap.period)} wide>
                  <p className="recap-card-lead">
                    {recap.totals.hearts > 0
                      ? `You hearted ${plural(recap.totals.hearts, 'event')}. Press I'll go on the next one and it counts here.`
                      : "Press I'll go on an event and it counts here: your map, your bird and your badges start with the first one."}
                  </p>
                </Card>
                <BirdCard recap={recap} />
                <NextCard recap={recap} eventHref={eventHref} />
                <BadgesCard recap={recap} />
              </div>
            )}
          </div>
        </div>
      )}

      <RecapStory
        key={story.run}
        recap={recap}
        open={story.open && recap !== null && !stale}
        onClose={closeStory}
        onPick={(id) => {
          setStory((s) => ({ ...s, open: false }))
          setParams(
            (next) => {
              next.delete('play')
              next.set('event', String(id))
              return next
            },
            { replace: true },
          )
        }}
        onFinish={() => {
          closeStory()
          // After the dialog has handed focus back and the page can scroll again.
          setTimeout(() => reportRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 260)
        }}
      />

      <EventPanel
        variant="overlay"
        open={panel.isOpen && recap !== null}
        event={panel.event}
        onChange={(changed) => panel.event && replacePick(panel.event.id, changed)}
        onClose={panel.close}
        signalSurface={null}
      />
    </div>
  )
}
