# What the simulated users show

Rerun it with `python -m synth simulate --users 200 --events 600 --days 30 --seed 7 --seeds 8`. The same seeds reproduce every number.

We cannot measure the recommender on real users yet, so we measure it on
simulated ones. Each simulated user is given tastes we chose, so we always know
what they truly want. For 30 days they browse a made-up calendar of campus
events while the real recommender code learns from what they do. Because the
truth is known, every ranking method can be scored exactly. The report asks
three questions and gives each one a chart.

Every scenario runs on 8 simulated campuses, each with its own students,
its own calendar and its own dice, all built from the same recipe. Each line in
a chart is their average on that day, and the faint band around it runs from the
lowest campus to the highest. One campus on its own wobbles by a point or so from
day to day, mostly with what its calendar happens to hold, and a bigger campus
wobbles just as much. The average of several wobbles far less, and the band shows
how far apart the campuses really are.

Cause comes before effect in every chart. A line is drawn in steps, one per day,
so a change that takes effect on a day starts exactly at that day's marker. Before
the taste shift the shifting users' world is identical in both scenarios, the same
people, the same calendar and the same dice, and a test checks that the two agree
exactly until the shift day.

The main measure is the top ten hit rate. Look at the ten events at the top of
a user's feed. The hit rate is how likely the user is to like, save, or attend
each of those ten, under the rule the simulated users decide by, averaged over
every session of the day. We chart that chance rather than the presses that
actually happened (those are kept beside it and agree on average) because the
chance carries no coin-flip noise, so a line moves only when the ranking or
the users move. A card the user has decided on leaves the feed, as it does in
the app, so every hit is a first decision and no card is ever counted twice.
Higher is better. The engagement rate is similar but counts every card the
user saw, not just the top ten.

## 1. Does the feed learn what each person likes

![Learning curves](learning_curve.svg)

Five ranking methods ran over the same population. The same people, the same
sessions, the same dice. Only the ordering differed, so the gaps between the
lines are caused by the ordering and nothing else. Chronological order is in
results.json but left off the chart, since it sits on the random line.

| line | what it is |
|---|---|
| random | shuffled cards, the floor. |
| population | one crowd-pleasing order for everyone, the best single feed. It changes only at an offline pass. |
| personalized | the real system, one feed per person. |
| oracle | ranked by each person's true tastes, the ceiling no ranking can beat. |

On day 0 nobody has a history, so every line but the ceiling starts near 6.5%.
The personalized line climbs from the first session as each person's own
clicks arrive, and by day 5 it is within a tenth of where it settles, 21.6%.
The crowd line moves only when an offline pass rebuilds the crowd table. It
steps up at the first pass, on day 4, and holds near 12.8% from there,
well above random at 8.9% and well below the personal feed. The ceiling
holds near 28.5% the whole time. The personal feed closes
56.1% of the gap between the best single feed and the ceiling.

## 2. What if the launch guess about the crowd is wrong

![Robustness](robustness.svg)

The system starts every new user from its picture of the crowd. At launch
that picture is a guess. This chart runs the system twice, once seeded with
the right picture and once with a wrong one that expects most students to want
lecture-style academic events, and puts each next to a fixed ranking that
keeps its starting picture forever.

| line | what it is |
|---|---|
| starts right, learns | the real system, seeded with the correct crowd picture, with all of its learning on. |
| starts wrong, learns | the real system, seeded with the wrong guess, learning on. |
| starts right, fixed | a fixed ranking seeded with the correct crowd picture. It never learns, so it holds roughly level. |
| starts wrong, fixed | the same fixed ranking seeded with the wrong guess. It never learns either, so the mistake never heals. |

On day 0 the two wrong-start lines serve the same academic-heavy feed and
score about 5.6%, clearly under both right-start lines. The
mistake has a real cost. The two fixed lines then hold their level for the
whole run, one right and one wrong, because nothing in them ever changes.

The two learning lines climb, and the wrong start climbs after the right
one. Two built-in loops do the work. Every user's own actions outweigh the
seeded guess in their personal feed, click by click, from the first
session. And at each offline pass the system recomputes its picture of the
crowd from what people actually did, which simply replaces the wrong table. By day 4
the wrong start has caught the right start, and from there the two learning
lines run together, settling at 21.7% and 21.4%. Both end well
above the fixed lines, 13.3% for the one that started right and
5.9% for the one that started wrong, because a feed tuned to each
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

People change. On day 10, 122 of the 200 users, most
of the campus, drop their old favourite topic and pick up the same new one.
Think of career fair week, or the first warm weekend of spring. The old
favourite starts to put them off. This chart scores only those users, with the
same measure as the first chart, the share of their top ten they went on to
act on, and the same two bounds.

Read the shape left to right. Every line but the ceiling starts at the same
low point, since nobody has a history yet. Before the shift the personalized line climbs
to about 21.1% as it learns each person's favourite, well above the
crowd line, which only knows what the campus as a whole likes. At the shift
both lines drop. The personalized line even sits below the random line for a
while, since a feed full of a topic its reader has gone off does worse than chance. The personalized
line falls furthest, to 7.2%, because it is the one confidently
serving the old favourite. Neither falls to zero, because some cards still
suit these users for other reasons, a free dinner, an evening slot.

Then the two lines part ways. The personalized feed learns from each user's
new clicks, helped by the exploration slot, which keeps one card in five for
something the feed has not shown. It is back ahead of the crowd line in 4 days, back within a fifth of its old level in 7 days,
and settles at 22.7% over the last third of the window. The crowd
ranking has no per-person learning at all. It changes only when an offline
pass rebuilds the crowd table from what everyone did, and a table built from
evidence needs time to see new behaviour. Each pass moves it. The table's
taste for the new topic rises, the shared feed gives the topic a bigger share
once that taste clears the crowd's favourites, and the crowd line edges up.
One row per pass.

| pass | the table's taste for the new topic | the new topic's share of the crowd's top ten | crowd line until the next pass |
|---|---|---|---|
| just after the shift | not rebuilt yet | 13.1% | 10.7% |
| day 12 | +0.05 | 15.2% | 11.8% |
| day 16 | +0.26 | 21.4% | 12.8% |
| day 20 | +0.40 | 25.7% | 13.8% |
| day 24 | +0.45 | 27.7% | 13.6% |
| day 28 | +0.45 | 27.8% | 13.7% |


The table warms to the new topic a pass at a time, from +0.05 at the first pass after the shift to +0.45 at the last.
Its taste is already above zero at the first pass, because the users who
switched pull it up at once, and it keeps climbing as the evidence of the
weeks they walked past the topic fades on a three-week clock.
The new topic's share of the crowd's top ten follows the table, from
13.1% just after the shift to 27.8% at the end.
A ten-card feed moves in whole cards, so the share moves in steps,
one at each pass that changes the table enough. The crowd line moves less than
the share, because a crowd feed serves the whole campus and these users press
a button on only a quarter of the cards they like. It averages
10.7% over the days before the table turned positive (day 12)
and 13.1% over the days after.
In the meantime only the personal feed moved, and the personal feed also
gains from each rebuilt table, through the prior it shrinks toward.

One honest caveat belongs here. Getting back ahead of the crowd is quick.
Getting all the way back is slower. The system remembers about three weeks of
history, so ten days of devotion to the old favourite does not evaporate in
two. A sharp mid-semester U-turn is the hardest case this system faces.
The exploration slot is the fix the design documents planned, and this run
already includes it. Without it, the new topic reached only about one card
in eight of those users' top ten by the end of a two-week window.

The dashed ceiling knows the true tastes at every moment, so it never dips.
If anything it rises for a few days at the shift, because a new interest meets
a backlog of listings these users never wanted before, then settles back as
they work through it. The gap between it and the personalized line after the
shift is the cost of having to learn the change from behaviour.

## 4. Who it works for

![Who it works for](subgroups.svg)

The same no-shift run, split by kind of user. Each row is one kind, by the
scene a user comes from, by how often they press a button at all, and by the
page they mostly browse on. The dots are each method's settled top ten hit
rate over the last third of the run, pooled over the campuses, and the line
between the crowd feed and the personal feed is what personalization adds for
that kind of user.

The personal feed helps arts goers most, by 12.7 points over the
crowd feed, and generalists least, by 1.3.
That is the expected order. Generalists like a little of everything, so there
is little for a personal feed to learn that the crowd does not already know.
Users who press a button often gain 11.4 points, and those who rarely
press anything gain 5.2.
The quiet ones still gain, from how long they look and what they open, but
the feed learns slower from them.

| kind of user | users per campus | random | crowd feed | personal feed | ceiling | personal minus crowd |
|---|---|---|---|---|---|---|
| career grinders | 40 | 9.2% | 11.7% | 23.1% | 30.6% | +11.4 points |
| free-food socialites | 38 | 11.8% | 21.0% | 27.0% | 34.5% | +6.0 points |
| generalists | 31 | 7.8% | 12.4% | 13.7% | 21.2% | +1.3 points |
| academics | 32 | 8.0% | 10.1% | 20.6% | 26.5% | +10.5 points |
| tech heads | 23 | 7.8% | 9.3% | 20.8% | 27.4% | +11.5 points |
| arts goers | 21 | 8.5% | 11.1% | 23.8% | 30.3% | +12.7 points |
| wellness and outdoors fans | 14 | 6.9% | 9.1% | 20.5% | 26.4% | +11.5 points |
| press a button rarely | 57 | 3.8% | 5.8% | 11.0% | 14.7% | +5.2 points |
| press a button sometimes | 98 | 9.0% | 13.0% | 22.7% | 30.0% | +9.7 points |
| press a button often | 46 | 14.8% | 20.9% | 32.3% | 42.3% | +11.4 points |
| browse mostly on the deck | 103 | 9.2% | 13.1% | 22.0% | 28.6% | +8.9 points |
| browse mostly on the grid | 97 | 8.6% | 12.5% | 21.2% | 28.5% | +8.7 points |

The personal feed also keeps its top ten varied. A run of cards resting on the
same tastes costs each next one a little more, so another kind of card comes
in after a while. Its top ten holds about 4.8 organizers and 3.5 topics.
The ceiling, which ranks by taste alone, holds 4.2 and 2.5, and the crowd feed,
which spreads over every kind of event by design, 5.9 and 6.0.
The simulated users never tire of seeing the same kind of card, so here the
variety can only cost, about a point of hit rate. Real people do tire of it.

## The engagement weights, in numbers

The last refit of the no-shift run happened on day 28. On each campus it read
1500 shown event-and-user pairs, of which about 507 ended in a
like or a save. The weights below are the average over the campuses. The refit barely moved the hand-set starting weights, which
is the quiet good news of this report. The guesses were close to what the
data says.

| signal | starting weight | refit weight |
|---|---|---|
| bias | -1.40 | -1.72 |
| dwell | +1.60 | +1.34 |
| detail | +1.30 | +1.08 |
| link | +2.00 | +1.74 |
| pass_ | -2.20 | -2.22 |
| seen_unmoved | -0.80 | -0.92 |
| rank | -0.35 | -0.49 |

## What this cannot prove

- The simulated users decide what they like with the same kind of arithmetic
  the recommender uses to guess. That flatters the absolute numbers. Trust the
  ordering of the lines and the sizes of the gaps, not the exact percentages.
- Simulated users do not get bored, lie, or share a laptop. Real behaviour will
  be messier in ways no simulation anticipates. This harness proves the
  machinery works before the mess arrives.
- Every hit is a first decision. An earlier draft kept serving cards the user
  had already saved and counted each re-press as a fresh hit, which doubled the
  personal feed's apparent lead over the crowd. These numbers are lower and
  honest. The same draft used a fixed calendar that drained as the days passed,
  so every line sank together late in the run. Events now keep arriving, each
  published one to three weeks ahead, the run starts mid-semester with the
  oldest listings partly decided already, and the lines level off instead.
- The crowd baseline is deliberately realistic. Scene sizes skew and everyone
  shares mild universal tastes, such as liking free food, so ranking by the
  crowd genuinely beats random and chronological here. An earlier draft used
  perfectly balanced opposing groups. Their average cancelled to nothing and
  the crowd ranking collapsed into chronological, which measured nothing.
- Every number is seeded and reproducible. The tests assert these seeded
  results, not universal truths.
- The bookkeeping check passed. Totals rebuilt from scratch agree with the
  running totals to 2.27e-13.
