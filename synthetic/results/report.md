# Synthetic-population results

`python -m synth simulate --users 200 --events 600 --days 14 --seed 7` — regenerate with the same seed to
reproduce. One command runs three scenarios on the same population: the learning
story (no interest shift), the refit rescue (naive engagement priors), and the
adaptation story (30% of users shift tastes mid-sim). One chart per question.

## 1. Does personalization learn? (no-shift run)

![Learning curves](learning_curve.svg)

Policies over the identical population (same users, same session schedule, same
reaction dice): **personalized** against **population** (the best uniform
treatment — the gap between them is the gain personalization has to prove),
**random** (floor) and **oracle** (true tastes, ceiling) as dashed bounds.
Chronological sits in random's band and is kept to the table. Each day scores
about 969 top-10 cards, so day-to-day wiggle of ±1.6% is sampling
noise, not signal; read the settled means:

| policy | hit-rate@10 | engagement rate | pairwise accuracy | cumulative positives |
|---|---|---|---|---|
| random | 23.5% | 22.9% | 50.8% | 5197 |
| chronological | 25.2% | 23.9% | 53.2% | 5249 |
| population | 29.8% | 29.3% | 41.2% | 6638 |
| personalized | 46.5% | 45.2% | 59.0% | 9350 |
| oracle | 55.7% | 53.2% | 89.0% | 12234 |

Personalized beats the best uniform treatment by **55.7%**
relative hit-rate@10; the remaining gap to the oracle is what better signals and
the similarity discount (v2) still have to earn.

The dotted verticals are the offline pass's engagement-weight refits (days 4, 8, 12;
population tastes recompute nightly and get no marker). **No step change is visible
at them, and none should be**: the shipped priors are already near-optimal on this
simulator — the last refit moved no weight by more than +0.21
(in-sample AUC 0.7883 fitted vs 0.7854 for the priors),
so the refit is insurance, not a correction. The test suite pins this down: a
paired same-seed run with refits disabled lands within noise of this one
(`test_refit_is_neutral_with_shipped_priors`). What a wrong ladder would do —
and why it cannot do much — is the next section.

## 2. What if the engagement priors are wrong? (the robustness scenario)

![Wrong priors](refit_rescue.svg)

Same population, same days, but the orange runs ship a deliberately miscalibrated
ladder (`simulate.NAIVE_PRIORS`): the plausible rookie mistake that **all engagement
is interest** — dwell overweighted, an active swipe-away scored as fascination
(+1.2 instead of −2.2), repeated ignored impressions scored as nothing. We expected
a refit-rescue story; the simulation told a better one, in two parts:

**The damage is real but bounded.** Before the first refit (day 4) the wrong
ladder averages **30.9%** against the shipped priors' **33.7%** — misread
implicit signals really do promote what users flick away. But it settles at
**45.1%**, within a couple of points of the shipped run's 46.5%.

**The healer is the architecture more than the refit.** The gray dashed twin never
refits and still settles at **44.7%** — the refit's own contribution is the
orange-minus-gray gap, +0.4%, within noise. What actually heals the
run: explicit outcomes enter the totals at confidence 1.0 and **replace** a pair's
implicit entry outright, so a wrong ladder's influence shrinks as real history
accumulates. Implicit evidence is junior by design; this scenario is that design
surviving its own worst case.

The refit still learns the right directions from the data — `pass_` moves
-0.30 off its wrong prior to +0.90, `seen_unmoved` is learned
back below zero (-0.08) — and a loose-shrink diagnostic fit puts the
data's own `pass_` near 0: on this simulator a pass is weakly informative,
because lurkers routinely pass events they later RSVP to. So the shipped −2.2
survives by shrinkage where the data is agnostic, and the honest takeaway is
that implicit-ladder calibration is not load-bearing here. The refit machinery
stays: a lurker-heavy real population leaves implicit signals in charge of far
more of the feed than this simulator does, and there the correction has teeth.

## 3. Does it follow a taste that changes? (the shift run)

![Adaptation](adaptation.svg)

65 of 200 users swap to a new topic on day
7 (the old one starts to grate). The chart shows the share of
their top-10 each ranker gives the NEW topic: the crowd ranking cannot react at
all (orange, flat), the oracle jumps instantly to the ideal share (violet,
dashed), and the personalized ranker climbs from the crowd's level toward the
oracle's: it **surfaces** the topic in 0 day(s), **matches** the crowd in
2 day(s), and ends the window at 29.7% against the crowd's 14.7% (oracle: 100.0%).
A ranker that learns only from what it already shows can lag a shifted taste in
a more siloed population than this one; DESIGN.md's planned exploration slot
stays the insurance for that case.

## The engagement fit, in numbers

Last refit of the no-shift run (day 12): 1500 shown pairs, 662 converted.

| feature | prior | fitted |
|---|---|---|
| bias | -1.40 | -1.58 |
| dwell | +1.60 | +1.51 |
| detail | +1.30 | +1.21 |
| link | +2.00 | +1.79 |
| pass_ | -2.20 | -2.21 |
| seen_unmoved | -0.80 | -0.67 |
| rank | -0.35 | -0.45 |

## Honest limitations

- The choice model's affinity is `taste · tags`, the same linear form the ranker
  assumes, so absolute lift is optimistic. The ordering of policies and the gaps
  to the oracle and the uniform baseline are the meaningful readings, not the
  absolute hit rates.
- Synthetic users do not get bored, lie, or share accounts; real engagement is
  noisier in ways no simulator anticipates.
- Read the pairwise-accuracy column with care: it conditions on sessions where
  a yes and a no were BOTH seen. A good ranker buries what the user would
  dislike, so its surviving pairs are rare near-ties and the column sinks as
  the ranking improves — exposure bias, not worse ordering. Hit-rate@10 and
  engagement rate are the headline metrics; pairwise is kept for the
  unpersonalized baselines, where exposure is policy-independent.
- The population baseline is non-degenerate BY DESIGN: archetype sizes skew
  and every user shares mild universal tastes (free food, evenings; see
  `users.SHARED`), so the crowd ranking beats chronological and random the way
  a real campus's would. The personalization gain is therefore the
  personalized-minus-population gap, not the gap to random. (An earlier draft
  used perfectly balanced, opposed archetypes; the crowd's per-tag means
  cancelled to ~0 and the population policy degenerated to chronological —
  a knife-edge case that flattered nothing but measured nothing either.)
- `rebuild` vs incremental totals agreed to 3.55e-14 at the end of the no-shift run
  (the `--check` invariant, exercised in-process).
