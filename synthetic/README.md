# synthetic, the recommender's wind tunnel

This package measures the recommender before any real user exists. It simulates
users whose tastes we chose, so the truth is always known. The simulated users
browse a made-up event calendar for two weeks. The real recommender code learns
from what they do, the exact modules the backend imports (`recommender/pecking.py`
and `recommender/engagement.py`). Because the truth is known, the gain from
personalization can be measured exactly. The approach follows the TRIPOD
validation idea from 1.205. Simulate a population, compare the personalized
feed against the best uniform feed, and read the curves.

```bash
cd synthetic && uv sync
uv run python -m synth simulate                 # full run, writes results/
uv run python -m synth simulate --quick         # CI size, seconds
uv run pytest -q                                # seeded regression tests
```

On Windows keep the venv short, for example `UV_PROJECT_ENVIRONMENT=C:\venvs\yb-synthetic uv sync`.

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

## The ranking methods compared

Every run plays the identical population through each method. Same people, same
sessions, same dice. Only the ordering differs.

| method | what it is |
|---|---|
| random | shuffled cards, the floor |
| chronological | soonest first, what the app shipped before this work |
| population | one crowd-pleasing order for everyone, the best single feed |
| personalized | the full system, one feed per person |
| oracle | ranked by true tastes, the ceiling |
| static | a fixed crowd table that is never recomputed, used by the wrong-beliefs scenario |

The headline measure is the top ten hit rate. Out of the ten events at the top
of a user's feed, it is the share the user went on to like, save, or attend.

## The three questions, one chart each

One command runs three scenarios on the same population and seed.
`learning_curve.svg` asks whether personalization learns at all, with no taste
shift in the way. `robustness.svg` asks what happens when the system is seeded
with a wrong picture of the crowd, and shows it healing while a never-updated
ranking stays wrong. `adaptation.svg` asks whether the feed follows a user whose
taste changes mid-run. Dotted vertical lines mark the offline passes, one style
and one name everywhere. Production runs the pass nightly. The simulation runs
it every four days so each pass lands as a visible step, and never on the day
the tastes shift.

Current headline numbers live in [results/report.md](results/report.md), with
seed 7, 200 users, 600 events and 30 days, a few minutes of pure Python for
all scenarios. `uv run python -m synth report` rewrites the report and the
charts from the saved `results.json` in a second, for prose or chart changes.
The tests rerun the same four scenarios. After a `simulate` run,
`SYNTH_RESULTS=results/results.json uv run pytest` lets them load those runs
instead of repeating them, which is what to do locally. CI leaves it unset. Personalized settles near 49 percent against 35 percent for the
best single feed, 25 percent for random order and 56 percent for the ceiling.
With learning on, a right start settles at 48 percent and a wrong start at 50,
while the fixed rankings that never learn settle at 35 percent (started right) and
21 percent (started wrong). After the mid-run shift, most of the campus taking
up the same new topic at once, the personal feed falls to 13 percent, below random, then is back
ahead of the crowd ranking in 9 days and within a fifth of its old level in
10, and settles near 49 percent over the last ten days. The crowd
ranking moves only when an offline pass rebuilds its table. It climbs at each
pass as the table warms to the new topic, a little at the first two passes and
in bigger steps once the topic clears the crowd's old favourites, from 23 percent
just after the shift to 36 percent over the last ten days, still well under the
personal feed.

## What this cannot prove

The simulated users decide what they like with the same kind of arithmetic the
recommender uses to guess, which flatters the absolute numbers. Read the
ordering and the gaps, not the exact percentages. Simulated users also do not
get bored, lie, or share laptops, so real signals will be messier. This harness
exists to prove the machinery, the totals, the caps, the fit and the nightly
pass, before that mess arrives. Everything is seeded, and the tests assert the
seeded results rather than universal truths.
