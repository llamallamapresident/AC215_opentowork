# synthetic, the recommender's wind tunnel

**At a glance**

| | |
|---|---|
| **What it is** | Simulated students with known tastes that measure the ranking, and the Vertex AI pipeline's training step |
| **Run it** | `uv run python -m synth simulate` (`--quick` for the CI size) · `uv run python -m synth evaluate --results results` |
| **Code** | `synth/users.py`, `events.py`, `behave.py`, `simulate.py`, `metrics.py`, `report.py`, `evaluate.py` (the gate), `tracking.py` (W&B) |
| **Configuration** | Command-line flags; `WANDB_API_KEY` (optional) turns on tracking |
| **Tests** | `uv run pytest -q` (about 5 minutes: it simulates) |
| **Container** | [`Dockerfile`](Dockerfile): the image every step of the recommender pipeline runs |

This package measures the recommender before any real user exists. It simulates
users whose tastes we chose, so the truth is always known. The simulated users
browse a made-up event calendar for thirty days. The real recommender code learns
from what they do, the exact modules the backend imports (`recommender/pecking.py`
and `recommender/engagement.py`). Because the truth is known, the gain from
personalization can be measured exactly. The approach follows the TRIPOD
validation idea from 1.205. Simulate a population, compare the personalized
feed against the best uniform feed, and read the curves.

```bash
cd synthetic && uv sync
uv run python -m synth simulate                 # full run: 8 campuses in parallel, writes results/
uv run python -m synth simulate --quick         # CI size, 2 small campuses, seconds
uv run python -m synth report                   # rewrite report.md and the charts from results.json
uv run pytest -q                                # seeded regression tests (simulates all 8 campuses)
SYNTH_RESULTS=results/results.json uv run pytest -q   # the same tests on the saved run, seconds
uv run python -m synth evaluate --results results     # the pipeline's gate; exit 1 on a fail
```

The Vertex AI pipeline in `pipelines/` runs `simulate`, `evaluate` and `publish`
in this package's image (`Dockerfile`); see `pipelines/README.md`.

On Windows keep the venv short, for example `UV_PROJECT_ENVIRONMENT=C:\venvs\yb-synthetic uv sync`.

### Tracking runs in Weights & Biases

```bash
uv sync --extra tracking                                  # adds wandb; CI never installs it
uv run --env-file ../.env python -m synth simulate        # WANDB_API_KEY from the repo-root .env
```

With a key set, each `simulate` logs one run to the `yardbird` project
(`WANDB_PROJECT` and `WANDB_ENTITY` override; the team's entity is
`dwang22-harvard-university`): the size, seeds, priors and git commit as config,
one row per simulated day with every ranking method's top-ten hit rate and
engagement, a summary with the lift over the crowd and chronological feeds, the
engagement fit (n, AUC next to the priors' AUC, weights) and the adaptation days,
and `results.json`, `report.md` and the charts as a versioned artifact. The run's
URL is printed with the headline. Without a key, or with `WANDB_MODE=disabled`,
nothing is logged and nothing else changes (`synth/tracking.py`).

## What is deliberately modeled, and why

| Thing | Why it is there |
|---|---|
| A shared taste layer (`users.SHARED`, everyone mildly likes free food and evenings and mildly minds sign-up forms) plus skewed scene sizes (`users.ARCHETYPE_WEIGHTS`) | This is the crowd average that new users are started from. Without it the opposing scenes cancel out, the crowd ranking collapses into date order, and the baseline measures nothing. Real campuses skew. |
| Keyword clusters that travel together (`ai` with `machine-learning` with `tech-talk`) | Real tags are redundant. When three tags ride the same events, no per-tag model can tell which one earned the click. The scoring has to cope with that. |
| Garnish tags (`free-food`, `evening`, `weekend`) leaning on some topics | A model can credit the garnish for the meal. If that happened, the crowd feed would beat the personalized one here, so the harness would catch it. |
| A per-event quality score that is not in any tag | Some events are simply better run. Everyone engages more with them, whatever the topic. One more reason single-tag evidence is kept on a short leash. |
| Read speed per user | Slow readers linger on everything. Time spent only means something relative to the person, which is the per-user centring's job. |
| Lurkers and non-dislikers | Many users rarely press anything explicit. For most pairs the quiet signals are the only evidence there will ever be. |
| A deck or grid preference per user, with surface-specific position bias | The two surfaces produce different signal mixes. Position is logged and used only when fitting, so a card never earns credit for having been placed on top. |
| Abandoned sessions, a card left on screen for up to two hours | The time caps must make an abandoned tab read as a long look, not as love. A test holds twins, one tidy and one messy, to the same learned tastes. |
| Daily taste drift plus a mid-run seasonal interest shift, half the users taking up the same new topic while the old favourite starts to grate | Tastes move. The decay and the bounded updates must follow a moving target, and the report measures how fast they do. |
| Organizers in every bag | Each event is listed by one of its topic's two organizers, or by a campus-wide aggregator (a quarter of all events), and carries `source:<org>` as the backend's bags do. The simulated users' tastes ignore organizers, so any taste the ranker learns for one is a by-product of the topics it lists. The variety pass and the reasons have to cope with that confound. |
| A decided card leaves the feed, for every ranking method | A card the user has saved or dismissed cannot be decided again, so a hit is a first decision. An earlier draft kept serving decided cards and counted every re-press as a fresh hit, which was most of the measured lift. |
| Keywords average inside a topic | Three synonyms on one talk are one talk. A plain sum made the users themselves reward tag count, the very thing the ranking's diagonal rule and discount refuse to do. |
| Position buys attention, never the decision | The top of a list gets a longer look and more opens for free. That is what the engagement fit's position covariate exists to absorb, and the decision draws sit at the same place in the random stream whatever the slot, so policies stay paired on decisions. |
| Explicit presses are rare, and steep in the taste | A quarter of the cards a user truly likes get a press, many users far fewer, and a merely pleasant card almost never. Most pairs end with only the quiet signals, as they will in production, and what a ranking puts in the top ten matters. |
| Events keep arriving, and the run starts mid-semester | Each event is published one to three weeks before it starts, so the feed always has a few weeks in front of it, like the real feed under the extractor's daily run. A fixed calendar drained as the run went on and every line sank together. Cards published before day 0 may already have been decided on, by the same decision rule, so the day-0 pool is not an untouched three weeks whose cream every policy skims for a fortnight. In the shift scenario the campus also organizes more of the season's topic from the shift day on, enough to lift the smallest scene to a typical favourite's share. |

## The ranking methods compared

Every run plays the identical population through each method. Same people, same
sessions, same dice. Only the ordering differs.

| method | what it is |
|---|---|
| random | shuffled cards, the floor |
| chronological | soonest first, what the app shipped before this work |
| population | one crowd-pleasing order for everyone, the best single feed |
| personalized | the full system with one feed per person, made of tag tastes with the co-occurrence discount, the clock's bonus, the neighbours' support and the exploration pass |
| oracle | ranked by true tastes, the ceiling |
| static | a fixed crowd table that is never recomputed, used by the wrong-beliefs scenario |

The headline measure is the top ten hit rate. Out of the ten events at the top
of a user's feed, it is how likely the user is to like, save, or attend each,
under the rule the simulated users decide by. The chance is charted rather than
the presses that happened (kept beside it, agreeing on average) because it has
no coin-flip noise, so a line moves only when the ranking or the users move. A
decided card leaves the feed, so every hit is a first decision.

## The three questions, one chart each

One command runs three scenarios on the same campuses. A campus is one seed,
with its own students, its own calendar and its own dice, all built from the
same recipe. Every scenario runs on eight campuses (seeds 7 to 14, `--seeds`
changes the count) in parallel on every core (`--workers`, or `SYNTH_WORKERS`),
and each chart line is their per-day mean with a faint band from the lowest
campus to the highest (`synth/batch.py`). One campus wobbles by a point or so
from day to day, mostly with what its calendar happens to hold, and a campus
four times bigger wobbled just as much (measured 2026-11-05), so more campuses,
not bigger ones, are what smooth the lines. Eight cut the wobble to about a
third, and the band shows how far apart campuses really are.
`learning_curve.svg` asks whether personalization learns at all, with no taste
shift in the way. `robustness.svg` asks what happens when the system is seeded
with a wrong picture of the crowd, and shows it healing while a never-updated
ranking stays wrong. `adaptation.svg` asks whether the feed follows a user whose
taste changes mid-run. Dotted vertical lines mark the offline passes, one style
and one name everywhere. Production runs the pass nightly. The simulation runs
it every four days so each pass lands as a visible step, and never on the day
the tastes shift.

Cause comes before effect. Lines and bands are drawn in steps, one per day, so a
change that takes effect on a day starts exactly at that day's marker. Before
the shift day, the shift scenario is the learning scenario, with the same people,
the same calendar and the same dice. The shift's own random draws come from a
separate stream, and the extra events the campus organizes for the new season
are listed only from the shift day on. A test checks that every policy's line
for the shifting users is identical in the two scenarios until the shift day.

Current headline numbers live in [results/report.md](results/report.md), with
eight campuses of 200 users, 600 events and 30 days each, about two minutes of
pure Python on sixteen cores for all scenarios. `uv run python -m synth report` rewrites the report and the
charts from the saved `results.json` in a second, for prose or chart changes.
The tests rerun the same four scenarios on the same eight campuses. After a
`simulate` run, `SYNTH_RESULTS=results/results.json uv run pytest` lets them
load those runs instead of repeating them, which is what to do locally. CI
leaves it unset, so it simulates all eight campuses on the runner's cores.
The numbers below are the means over the eight campuses.
Every hit is a first decision (a decided card leaves the feed, as in the app)
and the users press a button on a quarter of the cards they truly like, so the
rates are low. Personalized settles near 21.6 percent against 12.8 percent for
the best single feed, 9 percent for random order and about 28.5 percent for the
ceiling, closing a little over half of the gap between the best single feed and
the ceiling. With learning on, a right start and a wrong start both settle near
21.5 percent, while the fixed rankings that never learn hold at 13 percent
(started right) and 6 percent (started wrong). After the mid-run shift, most of
the campus taking up the same new topic at once, the personal feed falls to 7
percent, below random, then is back ahead of the crowd ranking in 4 days and
within a fifth of its old level in 7, and settles near 23 percent over the
last ten days, a little above its pre-shift level. The crowd ranking moves only when an
offline pass rebuilds its table. Its taste for the new topic climbs to clearly
positive over five passes, the topic's share of its top ten steps up at the
passes from 13 to 28 percent, and the crowd line climbs from 11 percent just
after the shift back to about 14, its own pre-shift level and still well under
the personal feed. The ceiling rises for a few days at the
shift, as a new interest meets a backlog of listings nobody in that group
wanted before, and is back at its usual level within a week.

Section 4 of the report splits the no-shift run by kind of user. Every kind
gains from the personal feed over the crowd feed. Generalists gain least, about
1 point, since they like a little of everything. Arts goers gain most, about
13. Users who press buttons often gain about 11 points, and those who rarely
press anything about 5. The feed learns from their looks and opens, only slower.
The variety pass, which breaks up runs of cards resting on the same tastes,
costs about a point of hit rate here. The simulated users never tire of
sameness, so here it can only cost. Real people do tire of it.

## What this cannot prove

The simulated users decide what they like with the same kind of arithmetic the
recommender uses to guess, which flatters the absolute numbers. Read the
ordering and the gaps, not the exact percentages. Simulated users also do not
get bored, lie, or share laptops, so real signals will be messier. This harness
exists to prove the machinery, the totals, the caps, the fit and the nightly
pass, before that mess arrives. Everything is seeded, and the tests assert the
seeded results rather than universal truths.
