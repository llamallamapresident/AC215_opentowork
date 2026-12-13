// How Yardbird sees the user, from GET /me/taste (TasteProfile): the top of /profile.
//
//   What Yardbird's         the written profile (backend persona.py), line by line, worded
//   assistant knows         to the user ("You usually pass on …"; the model's copy is in
//   about you               the third person), with the exact text it reads one tap away
//   What shapes your feed   the strongest likes and passes as diverging bars (passes to the
//                           left of the axis, likes to the right), each with one to three
//                           dots for its strength and where it comes from
//   Popular on campus       the crowd's favourites, which stand in where the user's own
//                           history says little
//
// The numbers are for drawing, never shown: a taste of 0.83 means nothing to a person.
// Every bar's meaning is also in words (its side, its strength, its origin), so nothing
// rests on color or length alone.
import { Link } from 'react-router-dom'
import { ORIGIN_WORDS, personaLinesForYou, termKindWord, termLabel } from '../profile.js'
import '../styles/profile.css'

const STRENGTH_WORDS = ['', 'light', 'medium', 'strong']

/** One to three dots, like the deck's "why" sheet. */
function Dots({ strength }) {
  return (
    <span className="prof-dots" aria-hidden="true">
      {[1, 2, 3].map((d) => (
        <i key={d} className={d <= strength ? 'on' : ''} />
      ))}
    </span>
  )
}

/** A section of the taste area: a card with its title and a line about what it shows. */
function TasteCard({ id, title, intro, className = '', children }) {
  return (
    <section className={`prof-card-section ${className}`} aria-labelledby={id}>
      <h2 id={id} className="prof-section-title">
        {title}
      </h2>
      {intro && <p className="prof-note">{intro}</p>}
      {children}
    </section>
  )
}

/** Down to the preferences on the same page, without touching the URL (the router owns it). */
export function jumpToPreferences(event) {
  const target = document.getElementById('preferences')
  // On /profile the preferences are a section of their own, opened by the address's hash:
  // the link's own navigation to #preferences opens it.
  if (!target || target.closest('[hidden]')) return
  event.preventDefault()
  const still = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  target.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' })
  target.focus({ preventScroll: true })
}

/** The written profile, one labelled line at a time, in the user's own terms; then the
 *  exact text the assistant reads, folded; `newcomer` adds what to do about an empty one. */
function PersonaLines({ summary, newcomer }) {
  const lines = personaLinesForYou(summary)
  return (
    <>
      <dl className="prof-persona">
        {lines.map((line, i) =>
          line.heading ? (
            <div key={i} className="prof-persona-line">
              <dt>{line.heading}</dt>
              <dd>{line.text}</dd>
            </div>
          ) : (
            <div key={i} className="prof-persona-line prof-persona-plain">
              <dd>{line.text}</dd>
            </div>
          ),
        )}
      </dl>
      {String(summary ?? '').trim() && (
        <details className="prof-persona-raw">
          <summary>The exact text the assistant reads</summary>
          <p>{summary}</p>
        </details>
      )}
      {newcomer && (
        <p className="prof-note prof-persona-next">
          Answer a few questions under{' '}
          <a href="#preferences" onClick={jumpToPreferences}>
            Your preferences
          </a>
          , or swipe on <Link to="/">Discover</Link>, and this fills in.
        </p>
      )}
    </>
  )
}

/** The likes and passes on one diverging axis: likes first, strongest at the top. */
function TasteBars({ likes, passes }) {
  const rows = [...likes.map((term) => ({ term, side: 'like' })), ...passes.map((term) => ({ term, side: 'pass' }))]
  const biggest = Math.max(1e-9, ...rows.map(({ term }) => Math.abs(term.taste)))
  return (
    <div className="prof-bars">
      <div className="prof-bars-legend" aria-hidden="true">
        <span />
        <span className="prof-axis-words">
          <span className="prof-axis-pass">Holds back</span>
          <span className="prof-axis-like">Pulls up</span>
        </span>
      </div>
      <ul className="prof-bar-list">
        {rows.map(({ term, side }) => {
          const share = Math.min(1, Math.abs(term.taste) / biggest)
          const label = termLabel(term)
          const origin = ORIGIN_WORDS[term.origin] ?? ''
          return (
            <li key={`${side}-${term.tag}`} className={`prof-bar-row prof-bar-${side}`} title={`${label}: ${side === 'like' ? 'pulls up' : 'holds back'}, ${STRENGTH_WORDS[term.strength] ?? ''}. ${origin}.`}>
              <span className="prof-bar-label">
                <span className="prof-bar-name">{label}</span>
                <span className="prof-bar-kind">{termKindWord(term)}</span>
              </span>
              <span className="prof-bar-track" aria-hidden="true">
                <span className="prof-bar-fill" style={{ '--share': share.toFixed(3) }} />
              </span>
              <Dots strength={term.strength} />
              <span className={`prof-origin prof-origin-${term.origin}`}>{origin}</span>
              <span className="sr-only">
                {side === 'like' ? ', pulls your feed up' : ', holds your feed back'} ({STRENGTH_WORDS[term.strength]})
              </span>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

/** The crowd's favourites: one-sided bars from a shared baseline. */
function CrowdBars({ crowd }) {
  const biggest = Math.max(1e-9, ...crowd.map((term) => Math.abs(term.taste)))
  return (
    <ol className="prof-bar-list prof-crowd">
      {crowd.map((term) => {
        const label = termLabel(term)
        return (
          <li key={term.tag} className="prof-bar-row prof-bar-crowd" title={`${label}: ${STRENGTH_WORDS[term.strength] ?? ''}`}>
            <span className="prof-bar-label">
              <span className="prof-bar-name">{label}</span>
              <span className="prof-bar-kind">{termKindWord(term)}</span>
            </span>
            <span className="prof-bar-track" aria-hidden="true">
              <span className="prof-bar-fill" style={{ '--share': Math.min(1, term.taste / biggest).toFixed(3) }} />
            </span>
            <Dots strength={term.strength} />
            <span className="sr-only"> ({STRENGTH_WORDS[term.strength]})</span>
          </li>
        )
      })}
    </ol>
  )
}

/** Grey blocks in the sections' shapes while GET /me/taste loads, so nothing jumps. */
function TasteSkeleton() {
  return (
    <div className="prof-taste" aria-busy="true" aria-label="Loading what Yardbird knows about you">
      <section className="prof-card-section prof-taste-persona">
        <span className="prof-skel prof-skel-title" />
        {[92, 76, 84, 58].map((w, i) => (
          <span key={i} className="prof-skel prof-skel-line" style={{ width: `${w}%` }} />
        ))}
      </section>
      <section className="prof-card-section prof-taste-bars">
        <span className="prof-skel prof-skel-title" />
        {[0, 1, 2, 3, 4].map((i) => (
          <span key={i} className="prof-skel prof-skel-bar" />
        ))}
      </section>
      <section className="prof-card-section prof-taste-crowd">
        <span className="prof-skel prof-skel-title" />
        {[0, 1, 2].map((i) => (
          <span key={i} className="prof-skel prof-skel-bar" />
        ))}
      </section>
    </div>
  )
}

/**
 * The taste area. `taste` is GET /me/taste's TasteProfile (null while it loads);
 * `error` a load failure, with `onRetry` to ask again.
 */
export default function TasteSummary({ taste, error, onRetry }) {
  if (error && !taste) {
    return (
      <div className="prof-taste">
        <section className="prof-card-section prof-taste-error" role="alert">
          <h2 className="prof-section-title">What Yardbird's assistant knows about you</h2>
          <p className="prof-note">We couldn't load this just now. Your preferences below still work.</p>
          <button type="button" className="btn" onClick={onRetry}>
            Try again
          </button>
        </section>
      </div>
    )
  }
  if (!taste) return <TasteSkeleton />

  const likes = taste.likes ?? []
  const passes = taste.passes ?? []
  const crowd = taste.crowd ?? []
  // Nothing of the user's own to show yet. `personalized` alone is not enough: a few
  // seconds on Discover record looks (implicit evidence) and turn it on long before
  // there is a taste to show or a line to write.
  const stated = Object.values(taste.stated ?? {}).some((picks) => Array.isArray(picks) && picks.length > 0)
  const newcomer = !taste.personalized || (!stated && likes.length === 0 && passes.length === 0)
  return (
    <div className="prof-taste">
      <TasteCard
        id="taste-persona"
        className="prof-taste-persona"
        title="What Yardbird's assistant knows about you"
        intro="Chat and your daily picks start from this. It comes from your picks and what you do here, never from anything you type."
      >
        <PersonaLines summary={taste.summary} newcomer={newcomer} />
      </TasteCard>

      <TasteCard
        id="taste-feed"
        className="prof-taste-bars"
        title="What shapes your feed"
        intro={likes.length || passes.length ? 'The biggest pulls on the order of your Discover deck. Longer bars count for more.' : null}
      >
        {likes.length || passes.length ? (
          <TasteBars likes={likes} passes={passes} />
        ) : (
          <div className="prof-empty">
            <p>Swipe a few cards on Discover and this fills in.</p>
            <Link to="/" className="btn">
              Go to Discover
            </Link>
          </div>
        )}
      </TasteCard>

      <TasteCard
        id="taste-crowd"
        className="prof-taste-crowd"
        title="Popular on campus"
        intro={crowd.length ? 'What students here save most. It fills in for you wherever your own history says little.' : null}
      >
        {crowd.length ? <CrowdBars crowd={crowd} /> : <p className="prof-empty-line">Nothing stands out on campus yet. Check back once more people have saved events.</p>}
      </TasteCard>
    </div>
  )
}
