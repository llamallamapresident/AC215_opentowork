# Synthetic-population results

`python -m synth simulate --users 60 --events 400 --days 14 --seed 7` — regenerate with the same seed to reproduce.

Five ranking policies over the identical simulated population (same users, same
session schedule, same reaction dice): the gap between **personalized** and
**population** is the gain from personalization over the best uniform treatment;
**oracle** (true tastes) is the ceiling; **chronological** is the app before this work.
The chart shows four: chronological sits in the same band as random and only
crowded the baselines; the table keeps it. Dashed lines are the bounds (the
random floor, the oracle ceiling), solid the contenders. Dotted verticals mark
the offline passes — each engagement-weight refit and the interest-shift day;
the population tastes recompute every night, so that pass has no marker of its own.

![Learning curves](learning_curve.svg)

## Settled performance (mean over the final third of days)

| policy | hit-rate@10 | engagement rate | pairwise accuracy | cumulative positives |
|---|---|---|---|---|
| random | 22.5% | 23.4% | 53.3% | 1492 |
| chronological | 21.1% | 21.9% | 51.7% | 1484 |
| population | 27.0% | 28.1% | 41.6% | 1860 |
| personalized | 38.7% | 38.1% | 39.4% | 2439 |
| oracle | 53.1% | 52.4% | 83.3% | 3510 |

Personalized beats the best uniform treatment by **43.4%** relative hit-rate@10; the remaining gap to the
oracle is what better signals and the similarity discount (v2) still have to earn.

## Adapting to an interest shift (intra-user heterogeneity)

22 of 60 users swap their taste to a new topic on
day 7 (the old one starts to grate). Days until the personalized
ranker **surfaces** the new topic (≥5% of its top-10): **0**; days until it
**matches** the crowd ranking's exposure of it: **0**. By the last day it gives the new topic **46%** of the shifted users' top-10 against the crowd ranking's **22%**: it does not just notice the shift, it overtakes the uniform treatment within the week.
A ranker that learns only from what it already shows can lag a shifted taste
(this run's population shares universal tags, which keep cross-topic events in
every top-10 and give the ranker evidence channels; a more siloed population
showed a multi-day match lag). DESIGN.md's planned exploration slot stays the
insurance for the siloed case.

## The engagement fit (offline pass)

The offline pass refit the weights on day(s) 4, 8, 12 (population tastes
recompute nightly). Last refit, day 12: 1500 shown pairs (621 converted); in-sample AUC **0.8232** against **0.8209** for the hand-set priors on the same pairs (the priors are already close; the fit is there for when real users are not).

| feature | prior | fitted |
|---|---|---|
| bias | -1.40 | -1.62 |
| dwell | +1.60 | +1.50 |
| detail | +1.30 | +1.23 |
| link | +2.00 | +1.82 |
| pass_ | -2.20 | -2.21 |
| seen_unmoved | -0.80 | -0.68 |
| rank | -0.35 | -0.48 |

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
- `rebuild` vs incremental totals agreed to 1.14e-13 at the end of the run (the
  `--check` invariant, exercised in-process).
