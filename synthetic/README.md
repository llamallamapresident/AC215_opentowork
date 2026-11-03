# synthetic — the recommender's wind tunnel

Simulated users with **known** tastes use the site day after day; the **real**
recommender code (`recommender/pecking.py` + `recommender/engagement.py`, the
exact modules the backend imports) learns from their behaviour; and because the
truth is known, the lift from personalization is measurable **before a single
real user exists**. The approach is 1.205's TRIPOD validation: simulate a
population, compare personalized against uniform treatments, read the hit-rate
curves.

```bash
cd synthetic && uv sync
uv run python -m synth simulate                 # full run, writes results/
uv run python -m synth simulate --quick         # CI size, seconds
uv run pytest -q                                # seeded regression tests
```

On Windows keep the venv short: `UV_PROJECT_ENVIRONMENT=C:\venvs\yb-synthetic uv sync`.

## What is deliberately modeled (and why)

| Thing | Why it is there |
|---|---|
| A shared taste layer (`users.SHARED`: everyone mildly likes free food and evenings, mildly minds sign-up forms) plus skewed archetype sizes (`users.ARCHETYPE_WEIGHTS`) | The population mean μ the hierarchical view shrinks toward. Without it the opposed archetypes cancel per tag and the crowd baseline degenerates to chronological — a knife-edge no real campus sits on, which made `population` look no better than `random`. |
| Keyword clusters that co-occur (`ai`+`machine-learning`+`tech-talk`) | Multicollinearity: per-tag attribution is confounded, as with the real classifier's open keywords. The p-norm scoring (and the v2 similarity discount) must cope. |
| `free-food`/`evening`/`weekend` leaning on some topics | Confounders: a model can credit the garnish for the meal. The eval would show it as population beating personalized. |
| A per-event quality scalar, not in the tag bag | A lurking common cause of engagement across users; one more reason per-tag evidence is shrunk. |
| Read speed (log-normal) | Slow readers dwell on everything; dwell only means something relative to the person — the per-user centring's job. |
| Explicitness (lurkers) and dislike propensity (many users never dislike) | The positive-only bias: implicit signals are the only evidence most pairs will ever have. |
| the deck-vs-discover preference, per-surface position bias and friction | The two surfaces produce different signal mixes; position is logged and used as a fit-only covariate so rank never buys an event credit. |
| Left-open sessions (10–120 min dwells) | The dwell-cap edge case: caps + saturation must make an abandoned tab read as a long look, not love. A test holds twins (with/without abandonments) to the same tastes. |
| Daily taste drift + a mid-sim interest shift (old topic starts to grate) | Intra-user heterogeneity: the 90-day decay and bounded shrinkage must track a moving target; the report measures days-to-adapt. |

## Policies and metrics

`random` (floor) / `chronological` (the app today) / `population` (the best
uniform treatment — the baseline that makes heterogeneity "actionable" when
beaten) / `personalized` (the full system: totals, engagement pseudo-outcomes,
population prior, nightly offline pass) / `oracle` (true tastes — the ceiling).

Metrics per day: hit-rate@10 (positives per top-10 card shown), engagement rate
(explicit positives per impression), pairwise accuracy (a yes ranked above a
no), cumulative positives; plus new-topic exposure around the shift, the
engagement fit's AUC against the priors', and the rebuild-vs-incremental totals
invariant.

One command runs three scenarios on the same population and seed, one chart per
question: `learning_curve.svg` (no interest shift — does personalization
learn?), `refit_rescue.svg` (deliberately wrong engagement priors — what does
the refit buy?), `adaptation.svg` (the shift run — does it follow a changed
taste?). Dotted verticals mark the engagement-weight refits: one style, one name.

**Current headline** (seed 7, 200 users, 600 events, 14 days, ~30 s pure
Python — see [results/report.md](results/report.md)): hit-rate@10 random 23.5% /
chronological 25.2% / population 29.8% / **personalized 46.5%** / oracle 55.7%
(~850 top-10 cards scored per day, so a point or two of daily wiggle is sampling
noise). A wrong engagement ladder costs about 4 points before the first refit
and the system heals — mostly because explicit outcomes (confidence 1.0) replace
a pair's implicit entry outright, as the never-refit twin on the same chart
shows; the fit still pulls the wrong weights toward the data's signs. After the
mid-sim shift the ranker surfaces the new topic immediately, matches the crowd's
exposure of it in 2 days, and ends the week giving it about twice the crowd's.

## Honest limitations

- The behaviour model computes affinity as `taste · tags` — the same linear
  form the ranker assumes — so absolute lift is optimistic. Read the ordering
  and the gaps (to `population` below, to `oracle` above), not the absolute
  percentages.
- Synthetic users don't get bored, lie, or share laptops. Real signals will be
  noisier in unanticipated ways; this harness exists so the *procedure* (totals,
  caps, fit, offline pass) is proven before the noise arrives.
- Everything is seeded; the tests are regression tests on those seeds, not
  theorems.
