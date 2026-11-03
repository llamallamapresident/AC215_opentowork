# Synthetic-population results

`python -m synth simulate --users 60 --events 400 --days 14 --seed 7` — regenerate with the same seed to reproduce.

Five ranking policies over the identical simulated population (same users, same
session schedule, same reaction dice): the gap between **personalized** and
**population** is the gain from personalization over the best uniform treatment;
**oracle** (true tastes) is the ceiling; **chronological** is the app before this work.
The chart shows four: chronological tracks population so closely here (see the
limitations) that drawing it only buried the baselines; the table keeps it. Dashed
lines are the bounds (the random floor, the oracle ceiling), solid the contenders.

![Learning curves](learning_curve.svg)

## Settled performance (mean over the final third of days)

| policy | hit-rate@10 | engagement rate | pairwise accuracy | cumulative positives |
|---|---|---|---|---|
| random | 17.8% | 17.3% | 47.5% | 1233 |
| chronological | 18.4% | 17.4% | 56.7% | 1255 |
| population | 18.5% | 17.4% | 56.7% | 1269 |
| personalized | 40.5% | 36.9% | 69.2% | 2432 |
| oracle | 54.2% | 49.7% | 100.0% | 3393 |

Personalized beats the best uniform treatment by **119.0%** relative hit-rate@10; the remaining gap to the
oracle is what better signals and the similarity discount (v2) still have to earn.

## Adapting to an interest shift (intra-user heterogeneity)

15 of 60 users swap their taste to a new topic on
day 7 (the old one starts to grate). Days until the personalized
ranker **surfaces** the new topic (≥5% of its top-10): **0**; days until it
**matches** the crowd ranking's exposure of it: **4**. The gap is the
exploration problem: a ranker that learns only from what it already shows is slow
to discover a taste it has no reason to serve. DESIGN.md's planned exploration
slot is the fix; this measures why it is worth building.

## The engagement fit (offline pass)

Refit on day 12 from 1500 shown pairs (609 converted); in-sample AUC **0.8386** against **0.8365** for the hand-set priors on the same pairs (the priors are already close; the fit is there for when real users are not).

| feature | prior | fitted |
|---|---|---|
| bias | -1.40 | -1.64 |
| dwell | +1.60 | +1.50 |
| detail | +1.30 | +1.25 |
| link | +2.00 | +1.86 |
| pass_ | -2.20 | -2.18 |
| seen_unmoved | -0.80 | -0.70 |
| rank | -0.35 | -0.49 |

## Honest limitations

- The choice model's affinity is `taste · tags`, the same linear form the ranker
  assumes, so absolute lift is optimistic. The ordering of policies and the gaps
  to the oracle and the uniform baseline are the meaningful readings, not the
  absolute hit rates.
- Synthetic users do not get bored, lie, or share accounts; real engagement is
  noisier in ways no simulator anticipates.
- `population` barely beats `chronological` HERE because the archetypes' tastes
  are balanced and opposed, so the crowd's per-tag means cancel toward zero. A
  real campus skews (free food is universally loved), so the population prior
  should do better in production than in this worst case for it.
- `rebuild` vs incremental totals agreed to 8.53e-14 at the end of the run (the
  `--check` invariant, exercised in-process).
