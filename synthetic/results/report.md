# What the simulated users show

Rerun it with `python -m synth simulate --users 200 --events 600 --days 30 --seed 7`. The same seed reproduces every number.

We cannot measure the recommender on real users yet, so we measure it on
simulated ones. Each simulated user is given tastes we chose, so we always know
what they truly want. For 30 days they browse a made-up calendar of campus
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
| starts right, learns | the real system, seeded with the correct crowd picture, with all of its learning on. |
| starts wrong, learns | the real system, seeded with the wrong guess, learning on. |
| starts right, fixed | a fixed ranking seeded with the correct crowd picture. It never learns, so it holds roughly level. |
| starts wrong, fixed | the same fixed ranking seeded with the wrong guess. It never learns either, so the mistake never heals. |

On day 0 the two wrong-start lines serve the same academic-heavy feed and
score about 19.9%, clearly under both right-start lines. The
mistake has a real cost. The two fixed lines then hold their level for the
whole run, one right and one wrong, because nothing in them ever changes.

The two learning lines climb, and the wrong start climbs after the right
one. Two built-in loops do the work. Every user's own actions outweigh the
seeded guess in their personal feed, click by click, from the first
session. And at each offline pass the system recomputes its picture of the
crowd from what people actually did, which simply replaces the wrong table. By day 5
the wrong start has caught the right start, and from there the two learning
lines run together, settling at 49.6% and 48.3%. Both end well
above the fixed lines, 35.0% for the one that started right and
20.8% for the one that started wrong, because a feed tuned to each
person beats even the best single feed.

The lesson is simple. A wrong guess is survivable when the system keeps
learning, and expensive when it does not. And learning is worth more than
guessing right, since the right-start fixed line never reaches either
learning line.

A related worry is the engagement ladder, the weights that turn viewing time
and clicks into evidence. We also ran that experiment, with a ladder wired to
read every dismissal as interest. The damage was small and healed even without
any refit, because a real action like a save or a dislike simply replaces the
guesswork for that event. A test keeps that finding pinned down.

## 3. Does it follow a taste that changes

![Adaptation](adaptation.svg)

People change. On day 10, 121 of the 200 users, most
of the campus, drop their old favourite topic and pick up the same new one.
Think of career fair week, or the first warm weekend of spring. The old
favourite starts to put them off. This chart scores only those users, with the
same measure as the first chart, the share of their top ten they went on to
act on, and the same two bounds.

Read the shape left to right. Before the shift the personalized line climbs
to about 45.6% as it learns each person's favourite, well above the
crowd line, which only knows what the campus as a whole likes. At the shift
both lines drop, and for a while both sit below the random line. A feed full
of a topic its reader has gone off does worse than chance. The personalized
line falls furthest, to 12.7%, because it is the one confidently
serving the old favourite. Neither falls to zero, because some cards still
suit these users for other reasons, a free dinner, an evening slot.

Then the two lines part ways. The personalized feed learns from each user's
new clicks, helped by the exploration slot, which keeps one card in five for
something the feed has not shown. It is back ahead of the crowd line in 9 day(s), back within a fifth of its old level in 10 days,
and settles at 48.5% over the last third of the window. The crowd
ranking has no per-person learning at all. It changes only when an offline
pass rebuilds the crowd table from what everyone did, and a table built from
evidence needs time to see new behaviour. Each pass moves it. The table's
taste for the new topic rises, the shared feed gives the topic a bigger share
once that taste clears the crowd's favourites, and the crowd line climbs a
step. One row per pass.

| pass | the table's taste for the new topic | the new topic's share of the crowd's top ten | crowd line until the next pass |
|---|---|---|---|
| just after the shift | not rebuilt yet | 11.0% | 23.4% |
| day 12 | -0.18 | 10.9% | 25.2% |
| day 16 | +0.01 | 11.2% | 26.5% |
| day 20 | +0.23 | 27.9% | 32.7% |
| day 24 | +0.39 | 36.3% | 38.3% |
| day 28 | +0.40 | 37.1% | 36.7% |

The first pass after the shift (day 12) comes only two days later. The table
has seen two days of new behaviour against weeks of old, so it moves least.
Each later pass has a week more of evidence behind it and moves further.
The first two passes lift the table's taste for the new topic from disliked
to merely ignored, and an ignored topic earns one card in ten, the same one
card a disliked topic gets from the floor share. A ten-card feed moves in
whole cards, so the share column holds still there. The crowd line still
edges up at those passes, because the same table cools on the old
favourites these users have gone off, and those cards give way to ones the
users like at their usual rate. Once the new topic's taste clears the
favourites, its share jumps and the crowd line climbs with it.
The crowd line rises at 4 of the 5 passes after the shift, and the share
of the new topic in its top ten goes from 11.0% just after the shift to
37.1% at the end. The feed stays a
mix even then, because a crowd feed serves the whole campus and the share
follows the crowd's taste rather than any one person's. That is the crowd
mechanism in one picture. Its table learns gradually, its feed follows the
table at every pass, and nothing moves at all between passes. In the
meantime only the personal feed moved, and the personal feed also gains from
each rebuilt table, through the prior it shrinks toward.

One honest caveat belongs here. Getting back ahead of the crowd is quick.
Getting all the way back is slower. The system remembers about three weeks of
history, so ten days of devotion to the old favourite does not evaporate in
two. A sharp mid-semester U-turn is the hardest case this system faces.
The exploration slot is the fix the design documents planned, and this run
already includes it. Without it, the new topic reached only about one card
in eight of those users' top ten by the end of a two-week window.

The dashed ceiling knows the true tastes at every moment, so it never dips.
The gap between it and the personalized line after the shift is the cost of
having to learn the change from behaviour.

## The engagement weights, in numbers

The last refit of the no-shift run happened on day 28. It read
1500 shown event-and-user pairs, of which 723 ended in a
like or a save. The refit barely moved the hand-set starting weights, which
is the quiet good news of this report. The guesses were close to what the
data says.

| signal | starting weight | refit weight |
|---|---|---|
| bias | -1.40 | -1.65 |
| dwell | +1.60 | +1.46 |
| detail | +1.30 | +1.22 |
| link | +2.00 | +1.80 |
| pass_ | -2.20 | -2.18 |
| seen_unmoved | -0.80 | -0.72 |
| rank | -0.35 | -0.48 |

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
  running totals to 2.84e-14.
