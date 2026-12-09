# recommender/

**At a glance**

| | |
|---|---|
| **What it is** | Pecking Order (the feed ranking) and the engagement model, as a pure Python package the backend imports |
| **Run it** | A library: nothing to start; the backend installs it as a path dependency |
| **Code** | `recommender/pecking.py`, `recommender/engagement.py`; the math in [`DESIGN.md`](DESIGN.md) |
| **Configuration** | None: every knob is a function argument (`pecking.Knobs`) |
| **Tests** | `uv run pytest -q` (74 tests, the retraining gate's included; no database, no network) |
| **Container** | None of its own: built into the backend and synthetic images |

Pecking Order, Yardbird's feed ranking, and the engagement model, as a pure Python
package: dictionaries and dataclasses in, numbers out. No database, no HTTP, no clock of
its own. The backend reads the stored totals and calls it to rank every feed
([`backend/app/ranking.py`](../backend/app/ranking.py)); the synthetic population runs the
same code to measure it ([`../synthetic`](../synthetic)); the Vertex AI pipeline trains and
gates the engagement model with it ([`../pipelines`](../pipelines)).

```
signals (♥, I'll go, passes, reading time) ──▶ engagement.py ──▶ per-pair outcomes
outcomes + each event's tags ──▶ pecking.py ──▶ tastes ──▶ scores, reasons, exploration ──▶ the ranked feed
```

## Running it

It is a library, not a service: nothing to start. The backend installs it as a path
dependency (`[tool.uv.sources]` in `backend/pyproject.toml`), so a change here is live in
the backend's dev environment.

```bash
cd recommender && uv sync
uv run python -c "from recommender import pecking, engagement; print('ok')"
```

## How it's organized

| File | What it does |
|---|---|
| `recommender/pecking.py` | Tastes from outcomes (with shrinkage toward the crowd and a 21-day half-life), the score as a sum of named parts (tags, the clock, neighbours, friends), the exact attribution behind each card's reasons, exploration slots and variety |
| `recommender/engagement.py` | The engagement model: a logistic regression with seven weights that turns implicit signals into the chance a student hearts or RSVPs; hand-set priors until enough data, then refit nightly and deployed only when `validate` passes on held-out pairs (AUC and log loss against the serving weights and the priors; [`docs/milestone5/ml-workflow.md`](../docs/milestone5/ml-workflow.md)) |
| `DESIGN.md` | The math, section by section |
| `PLAN.md` | The build order and what is still to come |
| `tests/` | The tests (below) |

## Configuration

None: every knob is a function argument (`pecking.Knobs`), so the backend and the
simulation pass their own. It has no runtime dependencies on purpose.

## Tests

```bash
cd recommender && uv sync && uv run pytest -q    # 67 tests; no database, no network
```

They check the math on small hand-made cases: tastes, attribution summing exactly to the
score, exploration and variety, the engagement fit. CI:
[`recommender.yml`](../.github/workflows/recommender.yml). How well the ranking does on
simulated students is measured in [`../synthetic`](../synthetic).

## Container

None of its own: it is built into the backend's image (and the synthetic one).

## More

- Decisions: [`docs/decisions/0006-engagement-signals.md`](../docs/decisions/0006-engagement-signals.md),
  `0007` (reasons and streams), `0008` (stated preferences and match tiers)
- Milestone 3's training and gating of the engagement model: [`docs/milestone3/README.md`](../docs/milestone3/README.md)
