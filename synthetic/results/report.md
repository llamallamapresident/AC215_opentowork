# What the simulated users show

Rerun it with `python -m synth simulate --users 200 --events 600 --days 21 --seed 7`. The same seed reproduces every number.

We cannot measure the recommender on real users yet, so we measure it on
simulated ones. Each simulated user is given tastes we chose, so we always know
what they truly want. For 21 days they browse a made-up calendar of campus
events while the real recommender code learns from what they do. Because the
truth is known, every ranking method can be scored exactly. The report asks
three questions and gives each one a chart.

The main measure is the top ten hit rate. Look at the ten events at the top of
a user's feed. The hit rate is the share of those ten the user went on to like,
save, or attend. Higher is better. The engagement rate is similar but counts
every card the user saw, not just the top ten.

## 1. Does the feed learn what each person likes

![Learning curves](learning_curve.svg)

Five ranking methods ran over the same population. The same people, the same
sessions, the same dice. Only the ordering differed, so the gaps between the
lines are caused by the ordering and nothing else.

| line | what it is |
|---|---|
| random | cards in a shuffled order. The floor. |
| chronological | soonest events first. What the app shipped before this work. In random's band, so the table keeps it and the chart omits it. |
| population | one crowd-pleasing order for everyone. The best single feed. |
| personalized | the real system. One feed per person. |
| oracle | a feed built from each user's true tastes. The ceiling no learner can pass. |

Settled results, averaged over the final third of the days.

| method | top ten hit rate | engagement rate | cumulative positives |
|---|---|---|---|
| random | 23.9% | 23.4% | 7826 |
| chronological | 23.3% | 23.1% | 7708 |
| population | 33.7% | 31.8% | 9954 |
| personalized | 47.9% | 45.7% | 14923 |
| oracle | 54.9% | 52.2% | 18036 |

The personalized feed reaches 47.9%. The best single
feed for everyone reaches 33.7%. That gap is the point of
personalizing at all, a relative gain of 41.9%. The distance still left to
the oracle is what better signals and smarter tag handling could still earn.

Each day scores about 957 top ten slots. At that sample size the daily
wiggle of a point or two is chance, so read the settled averages, not any one
day.

The dotted vertical lines mark the offline passes. An offline pass is the
system's overnight homework. It re-reads everything users did, refits the
weights that turn viewing time and clicks into evidence, and rebuilds its
picture of what the crowd likes. In production this runs every night. The
simulation runs it every 5 days instead (days 5, 10, 15, 20), purely so each
pass is far enough from the last one to show up as its own step in the
charts.

On this chart no step appears at the passes, and none should. The hand-set
starting weights are already close to what the refit finds, so here the pass
is insurance rather than a correction. A paired run with the refit switched
off lands within noise of this one, and a test pins that down. What happens
when the system starts out actually wrong is the next question.

## 2. What if our starting beliefs about the crowd are wrong

![Robustness](robustness.svg)

Before launch, someone has to guess what the crowd likes. Suppose the team
seeds the system with the belief that about six in ten users want lecture-style
academic events. In this population the real share is closer to four in ten.
The chart shows what happens next in three lines.

| line | what it is |
|---|---|
| starts right | a fixed ranking seeded with the correct crowd picture. It never learns, so it holds roughly level. The reference. |
| stays wrong | the same fixed ranking seeded with the wrong guess. It never learns either, so the mistake never heals. |
| starts wrong, learns | the real system, seeded with the same wrong guess, with all of its learning switched on. |

On day 0 the two wrong-start lines serve the same academic-heavy feed and
score about 23.5%, clearly under the right-beliefs reference. The
mistake has a real cost.

Then the learning line climbs away from its flat twin. Two built-in loops do
the work. Every user's own actions outweigh the seeded guess in their
personal feed, click by click, from the first session. And at each offline
pass the system recomputes its picture of the crowd from what people
actually did, which simply replaces the wrong table. By day 2 the
learning line has caught the right-beliefs reference. It then keeps climbing
past it, because a feed tuned to each person beats even the best single
feed. It settles at 47.1%, against 34.5% for
the right-beliefs reference and 23.5% for the ranking that
stays wrong.

The lesson is simple. A wrong guess is survivable when the system keeps
learning, and expensive when it does not.

A related worry is the engagement ladder, the weights that turn viewing time
and clicks into evidence. We also ran that experiment, with a ladder wired to
read every dismissal as interest. The damage was small and healed even without
any refit, because a real action like a save or a dislike simply replaces the
guesswork for that event. A test keeps that finding pinned down.

## 3. Does it follow a taste that changes

![Adaptation](adaptation.svg)

People change. On day 10, 101 of the 200 users, about
half the campus, drop their old favourite topic and pick up the same new one.
Think of career fair week, or the first warm weekend of spring. The old
favourite starts to put them off. This chart scores only those users, with the
same measure as the first chart, the share of their top ten they went on to
act on, and the same two bounds.

Read the shape left to right. Before the shift the personalized line climbs
to about 46.9% as it learns each person's favourite, well above the
crowd line, which only knows what the campus as a whole likes. At the shift
both lines drop, and for a while both sit below the random line. A feed full
of a topic its reader has gone off does worse than chance. The personalized
line falls furthest, to 9.2%, because it is the one confidently
serving the old favourite. Neither falls to zero, because some cards still
suit these users for other reasons, a free dinner, an evening slot.

Then the two lines part ways. The personalized feed learns from each user's
new clicks, helped by the exploration slot, which keeps one card in five for
something the feed has not shown. It is back ahead of the crowd line in 2 day(s), back within a fifth of its old level in 10 days,
and ends the window at 42.4%. The crowd ranking has no per-person
learning at all. It changes only when an offline pass rebuilds the crowd
table from what everyone did, and a table built from evidence needs time to
see new behaviour. At the first pass after the shift (day 15) it barely
moves, to 24.7%, because the shifted users have had only a few days
of the new topic. At the next pass (day 20) the table flips, the shared top
ten fills with the new topic, and the crowd line jumps to 58.6%, since half the
campus now loves the same thing. That is the crowd mechanism in one picture.
It is blunt and it is late, and in the meantime only the personal feed moved.

At the very end the crowd line even passes the personal one. The flipped
table hands those users a feed that is almost all their new favourite, while
the personal feed is still unlearning the old one. Production runs the pass
nightly, so in practice the two move together instead of the crowd arriving
in one jump.

One honest caveat belongs here. Getting back ahead of the crowd is quick.
Getting all the way back is slower. The system remembers about ninety days
of history, so ten days of devotion to the old favourite does not evaporate
in two. A sharp mid-semester U-turn is the hardest case this system faces.
The exploration slot is the fix the design documents planned, and this run
already includes it. Without it, the new topic reached only about one card
in eight of those users' top ten by the end of a two-week window.

The dashed ceiling knows the true tastes at every moment, so it never dips.
The gap between it and the personalized line after the shift is the cost of
having to learn the change from behaviour.

## The engagement weights, in numbers

The last refit of the no-shift run happened on day 20. It read
1500 shown event-and-user pairs, of which 716 ended in a
like or a save. The refit barely moved the hand-set starting weights, which
is the quiet good news of this report. The guesses were close to what the
data says.

| signal | starting weight | refit weight |
|---|---|---|
| bias | -1.40 | -1.56 |
| dwell | +1.60 | +1.54 |
| detail | +1.30 | +1.26 |
| link | +2.00 | +1.83 |
| pass_ | -2.20 | -2.17 |
| seen_unmoved | -0.80 | -0.67 |
| rank | -0.35 | -0.45 |

## What this cannot prove

- The simulated users decide what they like with the same kind of arithmetic
  the recommender uses to guess. That flatters the absolute numbers. Trust the
  ordering of the lines and the sizes of the gaps, not the exact percentages.
- Simulated users do not get bored, lie, or share a laptop. Real behaviour will
  be messier in ways no simulation anticipates. This harness proves the
  machinery works before the mess arrives.
- The crowd baseline is deliberately realistic. Scene sizes skew and everyone
  shares mild universal tastes, such as liking free food, so ranking by the
  crowd genuinely beats random and chronological here. An earlier draft used
  perfectly balanced opposing groups. Their average cancelled to nothing and
  the crowd ranking collapsed into chronological, which measured nothing.
- Every number is seeded and reproducible. The tests assert these seeded
  results, not universal truths.
- The bookkeeping check passed. Totals rebuilt from scratch agree with the
  running totals to 1.28e-13.
