"""Scoring helpers shared by the report and the tests."""
from __future__ import annotations

import bisect
import math

from recommender import engagement


def final_third_mean(series: list[float | None]) -> float | None:
    """The settled performance: the mean over the last third of the days, after
    the learner has had something to learn from."""
    tail = [v for v in series[len(series) - max(1, len(series) // 3):] if v is not None]
    return sum(tail) / len(tail) if tail else None


def auc(scored: list[tuple[float, bool]]) -> float | None:
    """Probability a random positive outscores a random negative (ties half)."""
    pos = sorted(s for s, y in scored if y)
    neg = sorted(s for s, y in scored if not y)
    if not pos or not neg:
        return None
    wins = sum(bisect.bisect_left(neg, s) + 0.5 * (bisect.bisect_right(neg, s) - bisect.bisect_left(neg, s))
               for s in pos)
    return wins / (len(pos) * len(neg))


def weights_auc(rows: list[tuple[dict, bool]], weights: dict[str, float] | None) -> float | None:
    """AUC of a weight vector on (aggregates, label) rows; None weights = priors."""
    w = weights or engagement.PRIORS
    scored = []
    for agg, label in rows:
        x = engagement.features(agg)
        z = w.get("bias", 0.0) + sum(w.get(k, 0.0) * x[k] for k in engagement.FEATURES)
        scored.append((z, label))
    return auc(scored)


def headline(results: dict) -> dict:
    """The numbers the report leads with, one row per policy."""
    out = {}
    for policy, m in results["policies"].items():
        out[policy] = {
            "hit10": round(final_third_mean(m["hit10"]) or 0.0, 4),
            "engagement": round(final_third_mean(m["engagement"]) or 0.0, 4),
            "pairwise": (round(final_third_mean(m["pairwise"]), 4)
                         if final_third_mean(m["pairwise"]) is not None else None),
            "cum_positives": m["cum_positives"][-1] if m["cum_positives"] else 0,
        }
    return out
