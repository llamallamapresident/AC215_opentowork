"""Engagement: what implicit signals are worth, learned against explicit outcomes.

The ladder problem: a dwell, a panel open, a link click are evidence of interest,
but hand-picking their values is arbitrary. This module makes them *predictions*
instead: a tiny logistic model estimates, from a pair's engagement trail, the
probability that the pair would end in an explicit positive (a heart, an RSVP).
That probability becomes the pair's implicit pseudo-outcome value, fed into the
same totals as the explicit ladder but counted with less than a full outcome's
confidence.

The weights start as HAND-SET PRIORS (below, each with its reason) and `fit`
re-estimates them from real (signals, explicit outcome) pairs once enough exist,
shrinking toward the priors so a small sample cannot swing them. Until then the
priors ARE the model: the backend stores the current weights and the nightly
offline pass refits.

Position bias: cards shown first get engaged with regardless of taste, so `rank`
(the mean list position the card was shown at) is a covariate during `fit` and
is EXCLUDED from the value at serve time (`implicit` zeroes it): we learn how
much engagement position alone explains, then refuse to credit it to the event.

Left-open pages: the dwell feature saturates (log-scale, ~30 s of real reading
is 1.0, and it is hard-capped) so two hours in an abandoned tab is worth about
as much as two minutes of reading. The clients also pause their dwell clocks on
hidden tabs and idle users, and the backend caps a single dwell signal; this is
the last line of defence, not the only one.

Retraining is gated (Milestone 5): the nightly pass fits on most pairs and keeps
the rest back (`is_holdout`), and `validate` deploys the new weights only when, on
the held-out pairs, they rank positives above negatives at least as well as the
weights serving now and as the priors, and are no worse calibrated (thresholds
below, each with its reason). A rejected fit leaves the serving weights alone.

Pure functions, no I/O: the backend and the synthetic simulator both import it.
"""
from __future__ import annotations

import bisect
import hashlib
import math
import random
from collections.abc import Iterable, Mapping

__all__ = [
    "PRIORS", "FEATURES", "IMPLICIT_CONFIDENCE", "IMPLICIT_CONFIDENCE_PASS",
    "DWELL_SATURATION_S", "DWELL_PAIR_CAP_MS", "DWELL_SIGNAL_CAP_MS",
    "HOLDOUT_SHARE", "MIN_HOLDOUT_PAIRS", "MIN_HOLDOUT_EACH", "AUC_FLOOR", "AUC_SLACK",
    "LOG_LOSS_SLACK", "MAX_ABS_WEIGHT",
    "features", "implicit", "fit", "is_holdout", "evaluate", "validate",
]

# Logistic-regression weights: log-odds of "this pair ends in an explicit
# positive" contributed by each feature. The priors encode, roughly:
#   bias          a merely-seen card converts ~20% of the time (sigmoid(-1.4))
#   dwell         ~30 s of genuine reading brings it to a coin flip
#   detail        opening the panel is a deliberate act, a bit weaker than reading
#   link          following the source link is the strongest pre-RSVP act
#   pass_         an active dismissal (a quick look and leave) is strong evidence against
#   seen_unmoved  shown again and again, never touched: a slow quiet no
#   rank          top-of-list cards get engagement for free (fit-only, see above)
PRIORS: dict[str, float] = {
    "bias": -1.4,
    "dwell": 1.6,
    "detail": 1.3,
    "link": 2.0,
    "pass_": -2.2,
    "seen_unmoved": -0.8,
    "rank": -0.35,
}
FEATURES: tuple[str, ...] = ("dwell", "detail", "link", "pass_", "seen_unmoved", "rank")

# How much of a real outcome one implicit pseudo-outcome is worth in the totals.
# Explicit outcomes enter with confidence 1; engagement is softer evidence. A pair
# the user actively passed over (the deck's swipe-away after a look of a second
# or more) is nearly a decision, so it counts for more than a card merely seen:
# without that, a dozen enthusiastic goings on a topic the user has since gone
# off take dozens of passes to unlearn.
IMPLICIT_CONFIDENCE = 0.4
IMPLICIT_CONFIDENCE_PASS = 0.7

DWELL_SATURATION_S = 30.0        # this much genuine attention scores 1.0
DWELL_PAIR_CAP_MS = 300_000      # a pair's lifetime dwell is believed up to 5 min
DWELL_SIGNAL_CAP_MS = 120_000    # a single dwell report is believed up to 2 min
RANK_SCALE = 30.0                # positions at or past this count as "deep in the list"

# The retraining gate (`validate`). Every check must pass for a fit to be deployed.
HOLDOUT_SHARE = 0.2      # pairs kept out of the fit to judge it on; chosen by a hash of the
                         # pair, so a pair stays on its side from one night to the next
MIN_HOLDOUT_PAIRS = 60   # fewer held-out pairs than this and an AUC is mostly noise
MIN_HOLDOUT_EACH = 10    # ... and at least this many of each label among them
AUC_FLOOR = 0.60         # a model that ranks a positive above a negative barely more often
                         # than a coin (0.5) is not worth replacing anything with
AUC_SLACK = 0.01         # no worse than the serving weights or the priors by more than this:
                         # the same tolerance as the offline gate (synthetic/synth/evaluate.py)
LOG_LOSS_SLACK = 0.02    # and no more than 2% worse calibrated than the serving weights. AUC
                         # only sees the order; the totals use the probability itself
                         # (value = 2p - 1), so a fit that orders well but is overconfident
                         # would still move every user's totals the wrong way
MAX_ABS_WEIGHT = 10.0    # a coefficient past this means the descent diverged


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def features(agg: Mapping[str, float]) -> dict[str, float]:
    """One pair's engagement aggregates -> model features, each roughly in [0, 1.5].

    `agg` keys (missing means 0 / unknown): `dwell_ms` (lifetime attention),
    `details`, `links`, `passes` (counts), `impressions` (times actually shown),
    `rank` (mean zero-based position when shown, None if unknown).
    """
    dwell_s = min(float(agg.get("dwell_ms") or 0), DWELL_PAIR_CAP_MS) / 1000.0
    rank = agg.get("rank")
    return {
        # Saturates just above two minutes' worth: even if every upstream cap
        # failed, a tab left open all night reads like a long, honest read.
        "dwell": min(math.log1p(dwell_s) / math.log1p(DWELL_SATURATION_S), 1.4),
        "detail": min(float(agg.get("details") or 0), 2.0) / 2.0,
        "link": min(float(agg.get("links") or 0), 1.0),
        "pass_": min(float(agg.get("passes") or 0), 2.0) / 2.0,
        "seen_unmoved": min(max(float(agg.get("impressions") or 0) - 1.0, 0.0), 4.0) / 4.0,
        "rank": min(float(rank), RANK_SCALE) / RANK_SCALE if rank is not None else 0.0,
    }


def implicit(agg: Mapping[str, float], weights: Mapping[str, float] | None = None) -> tuple[float, float]:
    """(value, confidence) of a pair's implicit pseudo-outcome, for the totals.

    value = 2*p - 1 in [-1, 1], where p is the model's conversion probability
    with the position term zeroed (we rank events, not slots). An impression
    with no engagement lands near -0.6: most merely-seen cards are quiet no's,
    and the per-user centring absorbs each user's own base rate. Returns
    confidence 0 when the pair has nothing at all: never shown, never opened,
    never followed. An open or a link with no impression counts (the backend
    keeps no impression for a card seen on a list, where its place on screen is
    not the user's choice, but opening it is).
    """
    w = weights or PRIORS
    if not any(float(agg.get(key) or 0) for key in ("impressions", "dwell_ms", "details", "links", "passes")):
        return 0.0, 0.0
    x = features(agg)
    z = w.get("bias", PRIORS["bias"])
    for name in FEATURES:
        if name == "rank":
            continue  # fit-only covariate: position explains engagement, not taste
        z += w.get(name, PRIORS[name]) * x[name]
    confidence = IMPLICIT_CONFIDENCE_PASS if float(agg.get("passes") or 0) > 0 else IMPLICIT_CONFIDENCE
    return 2.0 * _sigmoid(z) - 1.0, confidence


def fit(rows: Iterable[tuple[Mapping[str, float], bool]], priors: Mapping[str, float] = PRIORS,
        shrink_pairs: float = 400.0, min_pairs: int = 300, iters: int = 3000,
        lr: float = 0.5, seed: int = 0) -> tuple[dict[str, float] | None, dict]:
    """Re-estimate the weights from real pairs: (aggregates, ended-explicit-positive).

    Logistic regression by plain gradient descent (a handful of features; no
    dependency is worth it), with an L2 pull toward the priors equivalent to
    `shrink_pairs` imaginary pairs that agree with them: at n << shrink_pairs
    the data barely moves the priors, at n >> shrink_pairs the data wins.

    Returns (weights, info). weights is None when there is not enough to learn
    from (fewer than `min_pairs` pairs, or only one label present): keep the
    priors. info carries n, the positive rate, and in-sample AUC for the report.
    """
    data = [(features(agg), bool(label)) for agg, label in rows]
    n = len(data)
    pos = sum(1 for _, y in data if y)
    info: dict = {"n": n, "positives": pos}
    if n < min_pairs or pos == 0 or pos == n:
        info["kept_priors"] = True
        return None, info

    names = ("bias",) + FEATURES
    w = {k: priors.get(k, 0.0) for k in names}
    lam = shrink_pairs / n  # prior pull per observation
    for _ in range(iters):
        grad = {k: lam * (w[k] - priors.get(k, 0.0)) for k in names}
        for x, y in data:
            p = _sigmoid(w["bias"] + sum(w[k] * x[k] for k in FEATURES))
            err = p - (1.0 if y else 0.0)
            grad["bias"] += err / n
            for k in FEATURES:
                grad[k] += err * x[k] / n
        for k in names:
            w[k] -= lr * grad[k]
        if max(abs(g) for g in grad.values()) < 1e-6:
            break

    # In-sample AUC: how often a random positive outranks a random negative.
    info["auc"] = _auc([(_logit(w, x), y) for x, y in data], seed)
    info["kept_priors"] = False
    return {k: round(v, 6) for k, v in w.items()}, info


def _logit(w: Mapping[str, float], x: Mapping[str, float]) -> float:
    """The model's log-odds for one pair's features, position term included: the fit
    learns with it, so a fit is judged with it too."""
    return w.get("bias", PRIORS["bias"]) + sum(w.get(k, PRIORS[k]) * x[k] for k in FEATURES)


def _auc(scored: list[tuple[float, bool]], seed: int = 0) -> float | None:
    """How often a random positive outranks a random negative (ties count half); None
    without both labels. Over 20,000 pairs, a fixed sample of them."""
    if len(scored) > 20000:
        scored = random.Random(seed).sample(scored, 20000)
    pos_s = sorted(s for s, y in scored if y)
    neg_s = sorted(s for s, y in scored if not y)
    if not pos_s or not neg_s:
        return None
    wins = sum(bisect.bisect_left(neg_s, s) + 0.5 * (bisect.bisect_right(neg_s, s) - bisect.bisect_left(neg_s, s))
               for s in pos_s)
    return round(wins / (len(pos_s) * len(neg_s)), 4)


def is_holdout(key: str, share: float = HOLDOUT_SHARE) -> bool:
    """Whether the pair named `key` (say "user:event") is held out of the fit. A hash,
    not a random draw: the same pair is on the same side every night, so a fit is never
    judged on pairs an earlier fit was trained on."""
    digest = hashlib.sha256(key.encode()).digest()
    return int.from_bytes(digest[:8], "big") % 10_000 < share * 10_000


def evaluate(weights: Mapping[str, float], rows: Iterable[tuple[Mapping[str, float], bool]]) -> dict:
    """How well `weights` predict the labels of `rows` (aggregates, ended-positive):
    n, positives, AUC (ranking) and mean log loss (calibration; lower is better)."""
    data = [(features(agg), bool(label)) for agg, label in rows]
    scored = [(_logit(weights, x), y) for x, y in data]
    eps = 1e-6
    loss = sum(-math.log(min(max(_sigmoid(z) if y else 1.0 - _sigmoid(z), eps), 1.0)) for z, y in scored)
    return {"n": len(data), "positives": sum(1 for _, y in data if y), "auc": _auc(scored),
            "log_loss": round(loss / len(data), 4) if data else None}


def validate(candidate: Mapping[str, float], holdout: list[tuple[Mapping[str, float], bool]],
             current: Mapping[str, float], priors: Mapping[str, float] = PRIORS) -> dict:
    """The deployment gate: judge a fresh fit against the weights serving now and the
    priors, on pairs none of them was fit on. Returns {accepted, reason, checks, metrics}:
    accepted only when every check passes; reason names the first that failed."""
    cand, cur, pri = evaluate(candidate, holdout), evaluate(current, holdout), evaluate(priors, holdout)
    n, pos = cand["n"], cand["positives"]

    def at_least(value, bar):
        return value is not None and bar is not None and value >= bar

    checks = [
        {"name": "enough_holdout", "value": {"pairs": n, "positives": pos, "negatives": n - pos},
         "bar": {"pairs": MIN_HOLDOUT_PAIRS, "each": MIN_HOLDOUT_EACH},
         "passed": n >= MIN_HOLDOUT_PAIRS and min(pos, n - pos) >= MIN_HOLDOUT_EACH},
        {"name": "weights_sane", "value": max((abs(v) for v in candidate.values()), default=0.0),
         "bar": MAX_ABS_WEIGHT,
         "passed": all(math.isfinite(v) and abs(v) <= MAX_ABS_WEIGHT for v in candidate.values())},
        {"name": "auc_floor", "value": cand["auc"], "bar": AUC_FLOOR, "passed": at_least(cand["auc"], AUC_FLOOR)},
        {"name": "auc_vs_serving", "value": cand["auc"],
         "bar": round(cur["auc"] - AUC_SLACK, 4) if cur["auc"] is not None else None,
         "passed": cur["auc"] is not None and at_least(cand["auc"], cur["auc"] - AUC_SLACK)},
        {"name": "auc_vs_priors", "value": cand["auc"],
         "bar": round(pri["auc"] - AUC_SLACK, 4) if pri["auc"] is not None else None,
         "passed": pri["auc"] is not None and at_least(cand["auc"], pri["auc"] - AUC_SLACK)},
        {"name": "log_loss_vs_serving", "value": cand["log_loss"],
         "bar": round(cur["log_loss"] * (1 + LOG_LOSS_SLACK), 4) if cur["log_loss"] is not None else None,
         "passed": cand["log_loss"] is not None and cur["log_loss"] is not None
         and cand["log_loss"] <= cur["log_loss"] * (1 + LOG_LOSS_SLACK)},
    ]
    failed = next((c["name"] for c in checks if not c["passed"]), None)
    return {"accepted": failed is None, "reason": failed or "passed", "checks": checks,
            "metrics": {"candidate": cand, "serving": cur, "priors": pri}}
