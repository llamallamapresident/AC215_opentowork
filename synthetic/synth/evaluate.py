"""The gate: does a finished simulation clear the bar to be published?

The Vertex AI pipeline (pipelines/recommender_pipeline.py) runs simulate, then
this, and publishes the results only when every check passes. The same checks
run locally: `python -m synth evaluate --results results/` (exit 1 on a failure).

    personalization pays   the personalized feed's top-ten hit rate beats the crowd
                           feed's by at least `min_lift` (the best uniform feed is the
                           bar, synthetic/README.md) and beats the chronological feed
    the fit does no harm   when the engagement model was refit, its AUC is no worse than
                           the hand-set priors' on the same pairs (less `auc_slack`);
                           with too few pairs the priors stay and the check passes
    the totals rebuild     the stored totals equal a rebuild from scratch, the invariant
                           `app.ranking --check` holds production to

    gate(results, min_lift=0.10) -> {"passed": bool, "checks": [...], "summary": {...}}
"""
from __future__ import annotations

from . import tracking

MIN_LIFT = 0.10
AUC_SLACK = 0.01
REBUILD_TOLERANCE = 1e-6


def gate(results: dict, min_lift: float = MIN_LIFT, auc_slack: float = AUC_SLACK) -> dict:
    s = tracking.summarize(results)
    checks = []

    lift = s.get("lift/over_population")
    checks.append({"name": "beats_population", "passed": lift is not None and lift >= min_lift,
                   "value": lift, "bar": min_lift})
    chrono = s.get("lift/over_chronological")
    checks.append({"name": "beats_chronological", "passed": chrono is not None and chrono > 0,
                   "value": chrono, "bar": 0.0})

    auc, prior_auc = s.get("fit/auc"), s.get("fit/prior_auc")
    if auc is None or prior_auc is None:
        checks.append({"name": "fit_no_worse_than_priors", "passed": True, "value": None,
                       "bar": None, "note": "no refit (too few pairs): the priors stay"})
    else:
        checks.append({"name": "fit_no_worse_than_priors", "passed": auc >= prior_auc - auc_slack,
                       "value": auc, "bar": round(prior_auc - auc_slack, 4)})

    rebuild = s.get("invariant/rebuild_max_difference")
    checks.append({"name": "totals_rebuild", "passed": rebuild is not None and rebuild < REBUILD_TOLERANCE,
                   "value": rebuild, "bar": REBUILD_TOLERANCE})

    return {"passed": all(c["passed"] for c in checks), "checks": checks, "summary": s}


def gate_summary(verdict: dict) -> dict:
    """The verdict as flat W&B summary keys."""
    out = {"gate/passed": verdict["passed"]}
    for check in verdict["checks"]:
        out[f"gate/{check['name']}"] = check["passed"]
    return out
