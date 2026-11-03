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
| starts right, learns | the real system, seeded with the correct crowd picture, with all of its learning on. |
| starts wrong, learns | the real system, seeded with the wrong guess, learning on. |
| starts right, fixed | a fixed ranking seeded with the correct crowd picture. It never learns, so it holds roughly level. |
| starts wrong, fixed | the same fixed ranking seeded with the wrong guess. It never learns either, so the mistake never heals. |

On day 0 the two wrong-start lines serve the same academic-heavy feed and
score about 19.8%, clearly under both right-start lines. The
mistake has a real cost. The two fixed lines then hold their level for the
whole run, one right and one wrong, because nothing in them ever changes.

The two learning lines climb, and the wrong start climbs after the right
one. Two built-in loops do the work. Every user's own actions outweigh the
seeded guess in their personal feed, click by click, from the first
session. And at each offline pass the system recomputes its picture of the
crowd from what people actually did, which simply replaces the wrong table. By day 5
the wrong start has caught the right start, and from there the two learning
lines run together, settling at 47.0% and 47.9%. Both end well
above the fixed lines, 33.3% for the one that started right and
21.9% for the one that started wrong, because a feed tuned to each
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
to about 47.8% as it learns each person's favourite, well above the
crowd line, which only knows what the campus as a whole likes. At the shift
both lines drop, and for a while both sit below the random line. A feed full
of a topic its reader has gone off does worse than chance. The personalized
line falls furthest, to 9.5%, because it is the one confidently
serving the old favourite. Neither falls to zero, because some cards still
suit these users for other reasons, a free dinner, an evening slot.

Then the two lines part ways. The personalized feed learns from each user's
new clicks, helped by the exploration slot, which keeps one card in five for
something the feed has not shown. It is back ahead of the crowd line in 6 day(s), back within a fifth of its old level in 10 days,
and ends the window at 41.1%. The crowd ranking has no per-person
learning at all. It changes only when an offline pass rebuilds the crowd
table from what everyone did, and a table built from evidence needs time to
see new behaviour. And a ranking is a sort. The table's taste for the new
topic rises a little at every pass, but the shared top ten only changes once
that taste outranks the campus-wide favourites, free dinners and evening
slots. The first pass after the shift (day 12) comes two days later. The
table's taste for the new topic reads -0.14 after it, and the crowd line stays
at 21.3%, because the shifted users have barely seen their new topic
yet, let alone acted on it. By the next pass (day 16) a week of new behaviour
has piled up and the taste reads +0.03, still trailing the favourites, so the
crowd line sits at 22.1%. At the pass after that (day 20) it reads
+0.24, the new topic overtakes, and the shared top ten turns in one step, to
35.5% for these users. The spread keeps any one topic to about a quarter
of the ten, so the crowd feed stays a crowd feed even then. That is the crowd
mechanism in one picture. Its table learns gradually, its feed moves in steps,
and nothing moves at all until a pass rebuilds the table. In the meantime only
the personal feed moved, and the personal feed also gains from each rebuilt
table, through the prior it shrinks toward.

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

The last refit of the no-shift run happened on day 20. It read
1500 shown event-and-user pairs, of which 729 ended in a
like or a save. The refit barely moved the hand-set starting weights, which
is the quiet good news of this report. The guesses were close to what the
data says.

| signal | starting weight | refit weight |
|---|---|---|
| bias | -1.40 | -1.66 |
| dwell | +1.60 | +1.42 |
| detail | +1.30 | +1.20 |
| link | +2.00 | +1.77 |
| pass_ | -2.20 | -2.18 |
| seen_unmoved | -0.80 | -0.74 |
| rank | -0.35 | -0.47 |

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
