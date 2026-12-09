# The ML workflow: retraining, evaluation and gated deployment

Yardbird's feed is ranked by **Pecking Order** (`recommender/`), whose one learned part
in production is the **engagement model**: a small logistic regression that predicts,
from how a student engaged with a card (how long they read it, whether they opened it or
followed its link, whether they swiped past it, how often it was shown untouched), the
probability that the pair ends in a heart or an RSVP. That probability becomes the
pair's implicit evidence in every user's tastes, so the weights decide how much a look,
an open or a pass moves a feed ([`recommender/recommender/engagement.py`](../../recommender/recommender/engagement.py),
decision [0006](../decisions/0006-engagement-signals.md)). It starts from hand-set priors,
each with its reason, and is retrained from real behaviour.

The workflow has two loops, one per trigger the milestone names, and each ends in a gate:
a model that misses a threshold is never deployed.

| | New data: the nightly loop | Code changes: the Vertex AI loop |
|---|---|---|
| Trigger | The `ranker` CronJob, 07:55 UTC daily; it retrains only when the day brought new signals or decisions | A push to `main` that changes `recommender/`, `synthetic/` or `pipelines/` (`deploy.yml`) |
| Data | Real students' engagement and decisions, from Postgres | A synthetic population whose true tastes are known (`synthetic/`) |
| Training | The engagement model, on four fifths of the pairs | The real recommender code learning from simulated students for 10 or 30 days, refitting the engagement model nightly as production does |
| Evaluation | Held-out AUC and log loss of the new fit, the serving weights and the priors | Hit rate against known truth: personalized vs the crowd's and the chronological feed; the refit's AUC vs the priors'; an exact rebuild |
| Gate | [The nightly gate](#the-nightly-gate) | [The pipeline's gate](#the-pipelines-gate) |
| Deployed when it passes | The weights, into `signal_weights`, which every feed request reads | The commit's images, to the cluster (`deploy.yml` continues to its deploy job) |
| When it fails | The serving weights stay; the fit is recorded as rejected, with the check that failed | The deploy does not happen; the run summary shows the failed check |

```mermaid
flowchart TB
  subgraph nightly ["New data: the ranker CronJob, nightly"]
    d1[(event_signals, rsvps,<br/>interactions)] --> p1[pairs cut at the decision,<br/>evidence signals only]
    p1 --> f1{new data<br/>since the last fit?}
    f1 -- no --> skip[keep the serving weights]
    f1 -- yes --> s1[split by a hash of the pair:<br/>80% train, 20% held out]
    s1 --> t1[fit the logistic model,<br/>shrunk toward the priors]
    t1 --> e1[evaluate on the held-out pairs:<br/>new fit, serving weights, priors]
    e1 --> g1{every check<br/>passes?}
    g1 -- yes --> dep1[deploy: signal_weights]
    g1 -- no --> rej1[keep the serving weights]
    dep1 --> reg[(engagement_models:<br/>every fit, deployed or rejected)]
    rej1 --> reg
  end
  subgraph code ["Code changes: deploy.yml on main"]
    c1[push touching recommender/,<br/>synthetic/ or pipelines/] --> img[synthetic image at the commit]
    img --> v1[Vertex AI: simulate and train]
    v1 --> v2[evaluate and gate]
    v2 --> g2{passed?}
    g2 -- yes --> pub[publish results to GCS;<br/>image tagged :latest] --> dep2[deploy the commit to GKE]
    g2 -- no --> stop[no deploy;<br/>the failed check in the run summary]
  end
```

## The nightly loop (new data)

`python -m app.ranking --offline` ([`backend/app/ranking.py`](../../backend/app/ranking.py),
`retrain` and `offline`), run by the `ranker` CronJob ([`k8s/58-ranker.yaml`](../../k8s/58-ranker.yaml))
and by compose's `ranker` one-shot:

| Stage | What happens | Code |
|---|---|---|
| **Data** | Every (student, event) pair with evidence signals, with its explicit outcome if any. Signals are **cut at the decision** (plus two minutes): people reopen what they saved, and lifetime signals had taught the model that engagement follows a heart instead of predicting it. Looks on list surfaces (Catalog's grid) are left out: there the order on screen was not the student's choice | `FIT_SQL`, `fit_pairs` |
| **Preprocessing** | Each pair's aggregates become features: dwell on a log scale that saturates at about 30 s of reading and is capped (a tab left open overnight is not fascination), opens and passes capped and scaled, repeated untouched impressions, and the card's mean list position (a fit-only covariate that soaks up position bias and is zeroed at serving time) | `signals.aggregates_of`, `engagement.features` |
| **Trigger** | A digest of every pair's features and label; if it equals the last fit's, nothing new happened and nothing is trained (`--force-retrain` overrides) | `data_fingerprint` |
| **Split** | A fifth of the pairs is held out, chosen by a hash of the pair rather than at random, so a pair stays on the same side every night and a fit is never judged on pairs an earlier fit trained on | `engagement.is_holdout` |
| **Training** | Logistic regression by gradient descent, pulled toward the priors as if 400 imaginary pairs agreed with them, so a small sample cannot swing the weights; fewer than 300 training pairs and nothing is trained | `engagement.fit` |
| **Evaluation** | On the held-out pairs: AUC (does it rank pairs that end in a heart or RSVP above those that do not?) and log loss (are its probabilities right?), for the new fit, for the weights serving now, and for the priors | `engagement.evaluate` |
| **Gate** | Every check below must pass | `engagement.validate` |
| **Deployment** | The fit's weights replace `signal_weights`, which the feed reads on its next request; every user's totals are rebuilt under them in the same pass | `_deploy_weights`, `rebuild` |
| **Record** | One row in `engagement_models` per fit (migration 0025): deployed or rejected, the reason, the train and holdout sizes, every metric and check, the weights, the data fingerprint and the commit | `_record_model` |

### The nightly gate

| Check | Threshold | Why this threshold |
|---|---|---|
| `enough_holdout` | at least 60 held-out pairs, and at least 10 of each label | Below that an AUC is mostly noise: with a handful of positives, one pair moves it by several points |
| `weights_sane` | every weight finite and within ±10 | A coefficient past that means the descent diverged; the features are all within about [0, 1.5], so no honest weight needs to be that large |
| `auc_floor` | held-out AUC at least **0.60** | 0.5 is a coin. A model that orders pairs barely better than chance is not worth replacing anything with. The priors score about 0.76–0.77 on the synthetic population |
| `auc_vs_serving` | held-out AUC at least the serving weights' **minus 0.01** | A new model must not rank worse than what is serving now. The 0.01 allowance, the same as the pipeline gate's, keeps a fit that is equal within noise from being rejected for noise |
| `auc_vs_priors` | held-out AUC at least the priors' **minus 0.01** | The priors are the fallback with reasons behind every weight; a fit that cannot match them has learned something wrong |
| `log_loss_vs_serving` | held-out log loss at most **2% above** the serving weights' | AUC sees only the order. The totals use the probability itself (value = 2p − 1), so a fit that orders well but is overconfident would still push every student's tastes too far |

A fit that fails any check is recorded as `rejected` with the first failed check as its
reason, and the serving weights stay. The gate is pure code with its own tests
([`recommender/tests/test_engagement.py`](../../recommender/tests/test_engagement.py)): a fit
that beats the serving weights is deployed; one fitted to labels with no signal fails
`auc_floor`; one with every weight multiplied by four keeps the same AUC but fails
`log_loss_vs_serving`; too few held-out pairs fail `enough_holdout`; a diverged or NaN
weight fails `weights_sane`. [`backend/tests/test_retrain.py`](../../backend/tests/test_retrain.py)
runs the whole loop against Postgres: deployment and the registry row, rejection leaving
the serving weights untouched, no retraining without new data, nothing recorded under 300
pairs, and rollback.

### Operating it

```bash
kubectl -n yardbird create job --from=cronjob/ranker ranker-now      # run the nightly pass now
kubectl -n yardbird logs -f job/ranker-now                           # its summary: "model": {status, reason, auc, log_loss}
kubectl -n yardbird exec deploy/backend -- python -m app.ranking --models     # the registry, newest first
kubectl -n yardbird exec deploy/backend -- python -m app.ranking --rollback   # back to the previous deployed model
kubectl -n yardbird exec deploy/backend -- python -m app.ranking --rollback --model 12
kubectl -n yardbird exec deploy/backend -- python -m app.ranking --offline --force-retrain
```

Each `--rollback` goes one model further back (then to the priors), and is recorded in
the registry as a deployed row of its own (reason "rollback to model N" or "rollback to
the priors"), so the newest deployed row is always what serves; it rebuilds every user's
totals under the restored weights, and carries today's data fingerprint, so the next
night retrains only once new data arrives instead of at once redeploying what was rolled
back.

Weights the nightly pass wrote before this gate existed were fit on every pair, the
held-out ones included, so their held-out score is inflated. While no deployed registry
row stands behind the serving weights, a fit is judged against the priors instead.

**On today's data.** The dev database holds 44 labelled pairs, one of them positive, so
the pass trains nothing (`too_few_pairs`, under the 300 the fit needs) and the priors
serve, as designed: the model is only replaced once real students have produced enough
evidence to judge a replacement on. The gate is exercised on planted data in the tests
and on the synthetic population in the pipeline below.

## The Vertex AI loop (code changes)

A change to the ranking's code cannot be judged on real students before it ships, so it
is judged on simulated ones whose true tastes are known
([`synthetic/`](../../synthetic), [`pipelines/recommender_pipeline.py`](../../pipelines/recommender_pipeline.py)):

| Step | What it does |
|---|---|
| **simulate and train** | Synthetic students (archetypes with chosen tastes, some of whom change their minds mid-semester) browse a generated campus calendar for 10 days (CI size) or 30 (full size), on 2 or 8 campuses, while the real recommender code ranks their feeds, takes their signals and refits the engagement model nightly exactly as `app.ranking --offline` does. Five policies run side by side: random, chronological, the crowd's ranking, personalized, and an oracle that knows the truth |
| **evaluate and gate** | The checks below ([`synthetic/synth/evaluate.py`](../../synthetic/synth/evaluate.py)); the run, its daily curves and the verdict go to W&B (`dwang22-harvard-university/yardbird`) |
| **publish** | Only when the gate passed: the results to `gs://yardbird-ac215-pipelines/synthetic/runs/<run>/` and `.../latest/` |

### The pipeline's gate

| Check | Threshold | Why | Full-size run | CI-size run |
|---|---|---|---|---|
| `beats_population` | personalized top-ten hit rate at least **10% above** the crowd's ranking | Personalization is the product: if it is not clearly better than showing everyone the same popular list, it is not worth its complexity. 10% is well above the day-to-day wobble between campuses (about a point) | 68.8% | 38.5% |
| `beats_chronological` | above the soonest-first feed (lift > 0) | The baseline every calendar already has | +153.8% | +175.0% |
| `fit_no_worse_than_priors` | the refit engagement model's AUC at least the priors' **minus 0.01** | The same rule as the nightly gate: retraining must not make the model worse | 0.778 (bar 0.764) | 0.767 (bar 0.754) |
| `totals_rebuild` | the stored totals equal a rebuild from the history, to within 1e-6 | The incremental updates every click makes must agree exactly with recomputing from scratch, or tastes drift silently over a semester | 2e-13 | 2e-14 |

The full-size figures are the committed report's (`synthetic/results/`, 200 students, 600
events, 30 days, 8 campuses); the CI-size ones a local run of `--quick` on 2026-12-08.

### Automated, and gating the deploy

When a push to `main` touches `recommender/`, `synthetic/` or `pipelines/`, `deploy.yml`
calls [`ml-pipeline.yml`](../../.github/workflows/ml-pipeline.yml), which:

1. runs the pipeline's own tests (the spec compiles to the graph above);
2. builds the synthetic image at the pushed commit and pushes it to Artifact Registry,
   so the run uses exactly the code being deployed;
3. submits one run on Vertex AI Pipelines and waits for it
   (`recommender_pipeline.py submit --quick --verdict-out verdict.json --require-pass`);
4. reads the verdict from the run: the pipeline succeeds whether or not the gate passes
   (a failed gate only skips publish), so `gate_result` decides from the run's tasks:
   *passed* means the run succeeded **and** its publish task ran and succeeded, which only
   happens behind `passed == "true"`. It fails closed: a failed, cancelled or unfinished
   run, or a publish task that is missing or skipped, is not a pass. The gate's checks
   (read from the evaluate step's artifact) go into the run summary;
5. on a pass, tags the image `:latest` (what a manual `submit` runs by default); on a
   failure, exits non-zero, and the deploy job that needs it does not run.

It can also be started by hand from the Actions tab (**ml-pipeline → Run workflow**, quick
or full size), or from a laptop:

```bash
cd pipelines && uv run python recommender_pipeline.py submit \
    --bucket yardbird-ac215-pipelines \
    --service-account yardbird-pipelines@yardbird-ac215.iam.gserviceaccount.com \
    --quick --verdict-out verdict.json --require-pass        # exit 3 when the gate failed
```

Tests: [`pipelines/tests/test_gate_result.py`](../../pipelines/tests/test_gate_result.py)
(a passing run, a skipped publish, failed and unfinished runs, an unreadable verdict that
does not change the decision, and the command's exit codes).

## Why two loops

The two models answer different questions. The nightly loop asks whether **these weights**
predict **these students** better than the ones serving; only real behaviour can answer
that, and it changes every day. The Vertex loop asks whether **a change to the code**
still personalizes; only a population with known tastes can answer that before real
students see it. Synthetic behaviour is never used to set production weights: a fit on
simulated students mostly recovers the simulator's own assumptions, so the pipeline's
published weights are evidence, and the nightly loop alone deploys weights.
