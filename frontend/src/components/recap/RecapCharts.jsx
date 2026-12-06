// The recap's pictures, drawn in plain SVG and HTML with no chart library: a number that
// counts up, the 24-hour clock, the week's bars, the month's calendar and the year's
// grid, the topic and funnel bars, the badge rings and the goal bar.
//
// One look for every chart (styles/recap.css): the marks take their colors from custom
// properties, so the same component draws on the report's cards (theme colors) and on the
// story's dark slides (which set their own): --recap-mark picks out the one thing to see
// (the busiest hour, the top topic), --recap-rest draws the others, --recap-ramp-1..4 are
// the calendar's steps (one hue, light to dark, checked with the dataviz validator in
// both themes) and --recap-empty a day with nothing. Labels stay in the text colors;
// a colored mark beside them carries the meaning.
//
// Every chart says what it shows in words too: an aria-label for the whole picture,
// a <title> on each mark (the browser's tooltip on hover) and, for the clock and the
// calendar, a table for screen readers with every number.
import { useEffect, useState } from 'react'
import {
  LEVELS, clockWedges, dayLabel, formatNumber, goalParts, hourLabel, monthCells, peakWindow, plural, polar,
  weekdayRows, yearWeeks,
} from '../../recap.js'
import { usesTwelveHours } from '../../format.js'
import { CATEGORY_ICONS } from '../../art.js'

const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

/** A number that counts up from 0 to `target` once `active` (an ease-out over `duration`
 *  ms). Viewers who ask for reduced motion get the number at once. */
export function useCountUp(target, { active = true, duration = 1200 } = {}) {
  const [shown, setShown] = useState(null) // null: not animating, show the target
  useEffect(() => {
    if (!active || reduceMotion() || typeof requestAnimationFrame !== 'function') return undefined
    let frame = 0
    const start = performance.now()
    const tick = (now) => {
      const t = Math.min(1, (now - start) / duration)
      setShown(t < 1 ? target * (1 - (1 - t) ** 3) : null)
      if (t < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [target, active, duration])
  return shown ?? target
}

/** `value`, counting up while it comes into view. Whole numbers count in whole steps;
 *  halves (hours) and tenths (kilometres) count in tenths. */
export function CountUp({ value, active = true, duration }) {
  const shown = useCountUp(value, { active, duration })
  const whole = Number.isInteger(value)
  return <>{formatNumber(whole ? Math.round(shown) : Math.round(shown * 10) / 10)}</>
}

/** A category's icon (art.js CATEGORY_ICONS), stroked in the text color. */
export function CategoryIcon({ slug, size = 18 }) {
  const paths = CATEGORY_ICONS[slug] ?? CATEGORY_ICONS.other
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="recap-cat-icon">
      {paths.map((d) => <path key={d} d={d} />)}
    </svg>
  )
}

// -- the clock ------------------------------------------------------------------------------

const CLOCK = 240
const CLOCK_PAD = 30 // room for the hour labels around the face

/**
 * When their events started, on a 24-hour clock: a wedge per hour, as long as its share
 * of the busiest hour; the busiest hours are picked out and named in the middle. Midnight at the top,
 * noon at the bottom, labels at 12 AM, 6 AM, 12 PM and 6 PM.
 */
export function RadialClock({ hours, animate = true }) {
  const hour12 = usesTwelveHours()
  const wedges = clockWedges(hours, { size: CLOCK })
  const peak = peakWindow(hours, hour12)
  const c = CLOCK / 2
  const total = hours.reduce((sum, n) => sum + n, 0)
  const ticks = [0, 6, 12, 18].map((hour) => {
    const [x, y] = polar(c, c + 16, hour / 24)
    return { hour, x, y }
  })
  return (
    <figure className="recap-clock">
      <svg
        viewBox={`${-CLOCK_PAD} ${-CLOCK_PAD} ${CLOCK + CLOCK_PAD * 2} ${CLOCK + CLOCK_PAD * 2}`}
        role="img"
        aria-label={peak ? `Start times of ${plural(total, 'event')}; most at ${peak.label}` : 'No timed events'}
        className={animate ? 'recap-animate' : undefined}
      >
        <circle cx={c} cy={c} r={c * 0.98} className="recap-clock-face" />
        <circle cx={c} cy={c} r={c * 0.34} className="recap-clock-hub" />
        {/* The quarter-day spokes, faint, under the wedges. */}
        {[0, 6, 12, 18].map((hour) => {
          const [x0, y0] = polar(c, c * 0.34, hour / 24)
          const [x1, y1] = polar(c, c * 0.98, hour / 24)
          return <line key={hour} x1={x0} y1={y0} x2={x1} y2={y1} className="recap-clock-spoke" />
        })}
        {wedges.map((w) =>
          w.d ? (
            <path
              key={w.hour}
              d={w.d}
              className={`recap-wedge${peak?.hours.includes(w.hour) ? ' recap-wedge-peak' : ''}`}
              style={{ '--i': w.hour, transformOrigin: `${c}px ${c}px` }}
            >
              <title>{`${hourLabel(w.hour, hour12)}: ${plural(w.count, 'event')}`}</title>
            </path>
          ) : null,
        )}
        {ticks.map((t) => (
          <text key={t.hour} x={t.x} y={t.y} className="recap-clock-tick" textAnchor="middle" dominantBaseline="central">
            {hourLabel(t.hour, hour12)}
          </text>
        ))}
        {peak && (
          <>
            <text x={c} y={c - 6} className="recap-clock-peak" textAnchor="middle" dominantBaseline="central">
              {peak.label}
            </text>
            <text x={c} y={c + 15} className="recap-clock-peak-label" textAnchor="middle" dominantBaseline="central">
              busiest
            </text>
          </>
        )}
      </svg>
      <table className="sr-only">
        <caption>Events by starting hour</caption>
        <tbody>
          {hours.map((n, hour) => (n ? (
            <tr key={hour}>
              <th scope="row">{hourLabel(hour, hour12)}</th>
              <td>{n}</td>
            </tr>
          ) : null))}
        </tbody>
      </table>
    </figure>
  )
}

// -- the week -------------------------------------------------------------------------------

/** The days of the week as thin columns, the busiest one picked out and labelled. */
export function WeekdayBars({ rhythm }) {
  const rows = weekdayRows(rhythm)
  return (
    <figure className="recap-week" aria-label="Events by day of the week">
      <ol className="recap-week-bars">
        {rows.map((row, i) => (
          <li key={row.key} className={row.busiest ? 'recap-week-busiest' : undefined} title={`${row.key}: ${plural(row.count, 'event')}`}>
            <span className="recap-week-value">{row.busiest ? row.count : ''}</span>
            <span className="recap-week-track">
              <span className="recap-week-bar" style={{ '--share': row.share, '--i': i }} />
            </span>
            <span className="recap-week-day" aria-hidden="true">{row.short.slice(0, 1)}</span>
            <span className="sr-only">{`${row.key}: ${plural(row.count, 'event')}`}</span>
          </li>
        ))}
      </ol>
    </figure>
  )
}

// -- the calendar ---------------------------------------------------------------------------

/** The ramp's legend: none, then each step, up to "4+". */
export function RampLegend() {
  return (
    <div className="recap-legend" aria-hidden="true">
      <span>Fewer</span>
      {Array.from({ length: LEVELS + 1 }, (_, n) => (
        <span key={n} className={`recap-cell recap-level-${n}`} />
      ))}
      <span>More</span>
    </div>
  )
}

/** A month as a calendar, Sunday first: each day filled by how many events it had, the
 *  date written in it. */
export function MonthCalendar({ periodKey, days, animate = true }) {
  const weeks = monthCells(periodKey, days)
  const total = days.reduce((sum, d) => sum + d.count, 0)
  return (
    <figure className="recap-month">
      <div
        className={`recap-month-grid${animate ? ' recap-animate' : ''}`}
        role="img"
        aria-label={`${plural(days.length, 'day')} with an event, ${plural(total, 'event')} in all`}
      >
        {['S', 'M', 'T', 'W', 'T', 'F', 'S'].map((d, i) => (
          <span key={i} className="recap-month-head" aria-hidden="true">{d}</span>
        ))}
        {weeks.flat().map((cell, i) =>
          cell ? (
            <span
              key={cell.date}
              className={`recap-cell recap-level-${cell.level}`}
              style={{ '--i': i }}
              title={`${dayLabel(cell.date)}: ${cell.count ? plural(cell.count, 'event') : 'no events'}`}
            >
              {cell.day}
            </span>
          ) : (
            <span key={`blank-${i}`} className="recap-cell recap-cell-blank" aria-hidden="true" />
          ),
        )}
      </div>
      <RampLegend />
      <table className="sr-only">
        <caption>Days with events</caption>
        <tbody>
          {days.map((d) => (
            <tr key={d.date}>
              <th scope="row">{dayLabel(d.date)}</th>
              <td>{d.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}

/** A year as GitHub's contribution grid: a column per week, Sunday on top. */
export function YearCalendar({ year, days }) {
  const { columns, months } = yearWeeks(year, days)
  const total = days.reduce((sum, d) => sum + d.count, 0)
  return (
    <figure className="recap-year">
      <div className="recap-year-scroll">
        <div className="recap-year-months" aria-hidden="true" style={{ '--columns': columns.length }}>
          {months.map((m) => (
            <span key={m.label} style={{ gridColumnStart: m.column + 1 }}>{m.label}</span>
          ))}
        </div>
        <div
          className="recap-year-grid"
          style={{ '--columns': columns.length }}
          role="img"
          aria-label={`${plural(days.length, 'day')} with an event in ${year}, ${plural(total, 'event')} in all`}
        >
          {columns.map((column, x) =>
            column.map((cell, y) =>
              cell ? (
                <span
                  key={cell.date}
                  className={`recap-cell recap-level-${cell.level}`}
                  style={{ gridColumnStart: x + 1, gridRowStart: y + 1 }}
                  title={`${dayLabel(cell.date)}: ${cell.count ? plural(cell.count, 'event') : 'no events'}`}
                />
              ) : null,
            ),
          )}
        </div>
      </div>
      <RampLegend />
      <table className="sr-only">
        <caption>Days with events</caption>
        <tbody>
          {days.map((d) => (
            <tr key={d.date}>
              <th scope="row">{dayLabel(d.date)}</th>
              <td>{d.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}

// -- bars -----------------------------------------------------------------------------------

/** The categories they went to as bars, the biggest picked out; a category new to them
 *  says so. */
export function TopicBars({ rows, total }) {
  return (
    <ul className="recap-bars">
      {rows.map((row, i) => (
        <li key={row.slug} className={row.top ? 'recap-bar-top' : undefined}>
          <span className="recap-bar-label">
            <CategoryIcon slug={row.slug} size={16} />
            {row.label}
            {row.first_time && <span className="recap-new">New</span>}
          </span>
          <span className="recap-bar-track">
            <span className="recap-bar" style={{ '--share': row.share, '--i': i }} />
          </span>
          <span className="recap-bar-value">
            {row.count}
            <span className="recap-bar-share">{` · ${Math.round((100 * row.count) / Math.max(1, total))}%`}</span>
          </span>
        </li>
      ))}
    </ul>
  )
}

/** From what crossed their screen to what they went to: one bar per step, on one scale. */
export function FunnelBars({ rows }) {
  return (
    <ul className="recap-bars recap-funnel">
      {rows.map((row, i) => (
        <li key={row.key} className={row.key === 'went' ? 'recap-bar-top' : undefined}>
          <span className="recap-bar-label">{row.label}</span>
          <span className="recap-bar-track">
            <span className="recap-bar" style={{ '--share': Math.max(row.share, row.value ? 0.015 : 0), '--i': i }} />
          </span>
          <span className="recap-bar-value">{formatNumber(row.value)}</span>
        </li>
      ))}
    </ul>
  )
}

// -- badges ---------------------------------------------------------------------------------

/** A badge: its emoji in a ring that fills as it gets closer, full and lit once earned. */
export function Badge({ badge, index = 0 }) {
  const r = 26
  const length = 2 * Math.PI * r
  const share = badge.goal ? Math.min(1, badge.progress / badge.goal) : 0
  return (
    <li className={`recap-badge${badge.earned ? ' recap-badge-earned' : ''}`} style={{ '--i': index }}>
      <span className="recap-badge-medal">
        <svg viewBox="0 0 64 64" aria-hidden="true">
          <circle cx="32" cy="32" r={r} className="recap-badge-track" />
          <circle
            cx="32"
            cy="32"
            r={r}
            className="recap-badge-ring"
            strokeDasharray={`${length * share} ${length}`}
            transform="rotate(-90 32 32)"
          />
        </svg>
        <span className="recap-badge-emoji" aria-hidden="true">{badge.emoji}</span>
      </span>
      <span className="recap-badge-name">{badge.name}</span>
      <span className="recap-badge-hint">{badge.earned ? badge.description : badge.hint}</span>
      <span className="sr-only">{badge.earned ? 'Earned.' : `${formatNumber(badge.progress)} of ${formatNumber(badge.goal)}.`}</span>
    </li>
  )
}

export function BadgeGrid({ badges, limit }) {
  const shown = limit ? badges.slice(0, limit) : badges
  return (
    <ul className="recap-badges">
      {shown.map((badge, i) => <Badge key={badge.key} badge={badge} index={i} />)}
    </ul>
  )
}

// -- the goal -------------------------------------------------------------------------------

/** This month against last month's count: what is done, what is planned on top of it
 *  (hatched), and a mark at the number to beat. */
export function GoalBar({ goal }) {
  const parts = goalParts(goal)
  return (
    <figure className="recap-goal" aria-label={`${goal.went} of ${goal.goal} so far, ${goal.planned} more planned`}>
      <div className="recap-goal-track">
        <span className="recap-goal-done" style={{ width: `${parts.done * 100}%` }} />
        <span className="recap-goal-planned" style={{ left: `${parts.done * 100}%`, width: `${parts.planned * 100}%` }} />
        <span className="recap-goal-mark" style={{ left: `${parts.mark * 100}%` }} />
      </div>
      <figcaption className="recap-goal-legend">
        <span><i className="recap-key recap-key-done" />{plural(goal.went, 'event')} so far</span>
        {goal.planned > 0 && <span><i className="recap-key recap-key-planned" />{goal.planned} planned</span>}
        <span className="recap-goal-target">{`${goal.goal} to beat last month`}</span>
      </figcaption>
    </figure>
  )
}

/** The events they went to, one dot each, popping in one after another. */
export function DotRow({ count, max = 60 }) {
  const shown = Math.min(count, max)
  return (
    <div className="recap-dots" aria-hidden="true">
      {Array.from({ length: shown }, (_, i) => <span key={i} style={{ '--i': i }} />)}
      {count > max && <em>{`+${formatNumber(count - max)}`}</em>}
    </div>
  )
}
