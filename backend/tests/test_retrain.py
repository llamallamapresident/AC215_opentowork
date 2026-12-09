"""The engagement model's gated retraining (Milestone 5): app/ranking.py `retrain`,
`models`, `rollback`, and the nightly pass that runs them.

The fits run on planted pairs passed in directly (labels drawn from a known logistic
model), so a test decides whether the data has signal; one test reads real pairs from
the database. Every test starts from the priors and an empty registry, and puts back
the table it found, since the feed reads signal_weights.
"""
import json
import math
import random

import pytest

from app import db, ranking
from recommender import engagement

TRUTH = {"bias": -1.0, "dwell": 2.0, "detail": 0.8, "link": 1.5, "pass_": -2.5,
         "seen_unmoved": -0.5, "rank": -0.6}


def planted(n: int, seed: int = 7, signal: bool = True) -> list[tuple[str, dict, bool]]:
    """(key, aggregates, label) pairs. With `signal` the labels follow TRUTH; without,
    they are coin flips that nothing in the aggregates predicts."""
    rng = random.Random(seed)
    pairs = []
    for i in range(n):
        agg = {"impressions": rng.randint(1, 5), "dwell_ms": int(rng.expovariate(1 / 15) * 1000),
               "details": int(rng.random() < 0.25), "links": int(rng.random() < 0.1),
               "passes": int(rng.random() < 0.2), "rank": rng.randint(0, 30)}
        x = engagement.features(agg)
        z = TRUTH["bias"] + sum(TRUTH[k] * x[k] for k in engagement.FEATURES)
        p = 1 / (1 + math.exp(-z)) if signal else 0.3
        pairs.append((f"{seed}-{i}:{i}", agg, rng.random() < p))
    return pairs


@pytest.fixture(autouse=True)
def clean_model_tables():
    with db.connect() as conn:
        weights = conn.execute("SELECT feature, weight, source, n_pairs, auc, updated_at FROM signal_weights").fetchall()
        conn.execute("DELETE FROM signal_weights")
        conn.execute("DELETE FROM engagement_models")
    yield
    with db.connect() as conn:
        conn.execute("DELETE FROM signal_weights")
        conn.execute("DELETE FROM engagement_models")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO signal_weights (feature, weight, source, n_pairs, auc, updated_at)"
                            " VALUES (%(feature)s, %(weight)s, %(source)s, %(n_pairs)s, %(auc)s, %(updated_at)s)",
                            weights)


def serving(conn=None) -> dict:
    """The weights the feed reads; pass the test's connection to see its uncommitted writes."""
    if conn is None:
        with db.connect() as own:
            return serving(own)
    return {r["feature"]: r["weight"] for r in conn.execute("SELECT feature, weight FROM signal_weights")}


def registry() -> list[dict]:
    with db.connect() as conn:
        return conn.execute("SELECT * FROM engagement_models ORDER BY id").fetchall()


def test_a_fit_that_passes_the_gate_is_deployed_and_recorded():
    with db.connect() as conn:
        result = ranking.retrain(conn, pairs=planted(3000))
    assert result["trained"] and result["status"] == "deployed" and result["reason"] == "passed", result
    assert result["train"] + result["holdout"] == 3000 and 450 < result["holdout"] < 750
    assert result["auc"]["candidate"] >= result["auc"]["priors"] - engagement.AUC_SLACK
    weights = serving()
    assert set(weights) == {"bias", *engagement.FEATURES}
    (row,) = registry()
    assert row["status"] == "deployed" and row["id"] == result["model"]
    assert row["weights"] == weights  # what was recorded is what serves
    checks = {c["name"]: c["passed"] for c in row["metrics"]["checks"]}
    assert checks == {name: True for name in ("enough_holdout", "weights_sane", "auc_floor", "auc_vs_serving",
                                              "auc_vs_priors", "log_loss_vs_serving")}
    assert row["metrics"]["holdout"]["candidate"]["n"] == row["n_holdout"]
    with db.connect() as conn:
        assert conn.execute("SELECT DISTINCT source FROM signal_weights").fetchone()["source"] == "learned"


def test_a_fit_without_signal_is_rejected_and_the_serving_weights_stay():
    with db.connect() as conn:
        ranking._deploy_weights(conn, dict(TRUTH), 1000, 0.75, ranking._now(None))
        result = ranking.retrain(conn, pairs=planted(3000, seed=11, signal=False))
    assert result["trained"] and result["status"] == "rejected"
    assert result["reason"] in ("auc_floor", "auc_vs_serving"), result
    assert serving() == TRUTH  # untouched
    (row,) = registry()
    assert row["status"] == "rejected" and row["reason"] == result["reason"]


def test_it_retrains_only_on_new_data_unless_forced():
    pairs = planted(3000)
    with db.connect() as conn:
        first = ranking.retrain(conn, pairs=pairs)
        again = ranking.retrain(conn, pairs=pairs)
        assert again == {"trained": False, "reason": "no_new_data", "pairs": 3000, "last_model": first["model"]}
        more = ranking.retrain(conn, pairs=pairs + planted(50, seed=99))
        assert more["trained"]
        forced = ranking.retrain(conn, pairs=pairs + planted(50, seed=99), force=True)
        assert forced["trained"] and forced["model"] > more["model"]
    assert len(registry()) == 3


def test_too_few_pairs_trains_nothing_and_records_nothing():
    with db.connect() as conn:
        result = ranking.retrain(conn, pairs=planted(200))
    assert result["trained"] is False and result["reason"] == "too_few_pairs"
    assert registry() == [] and serving() == {}


def test_rollback_walks_back_one_model_at_a_time_then_to_the_priors():
    today = planted(3000, seed=2)
    with db.connect() as conn:
        first = ranking.retrain(conn, pairs=planted(3000, seed=1))
        first_weights = serving(conn)
        second = ranking.retrain(conn, pairs=today)
        second_weights = serving(conn)
        assert first["status"] == second["status"] == "deployed" and second_weights != first_weights

        back = ranking.rollback(conn, pairs=today)
        assert back["reason"] == f"rollback to model {first['model']}"
        assert serving(conn) == first_weights
        newest = ranking.models(conn)[0]
        assert newest["id"] == back["model"] and newest["status"] == "deployed"
        assert newest["reason"] == back["reason"]
        # The rollback carries today's data, so tonight's pass does not redeploy `second`.
        assert ranking.retrain(conn, pairs=today)["reason"] == "no_new_data"

        further = ranking.rollback(conn, pairs=today)  # nothing older than `first`
        assert further["reason"] == "rollback to the priors" and serving(conn) == {}
        assert ranking.rollback(conn, pairs=today)["reason"] == "rollback to the priors"  # stays there

        by_id = ranking.rollback(conn, second["model"], pairs=today)
        assert serving(conn) == second_weights and by_id["reason"] == f"rollback to model {second['model']}"
        with pytest.raises(ValueError):
            ranking.rollback(conn, 999_999, pairs=today)


def test_rollback_with_one_model_goes_back_to_the_priors():
    with db.connect() as conn:
        ranking.retrain(conn, pairs=planted(3000))
        assert serving(conn)
        result = ranking.rollback(conn, pairs=planted(3000))
    assert result["reason"] == "rollback to the priors" and serving() == {}


def test_weights_from_before_the_gate_are_not_the_bar():
    """Weights the old pass wrote were fit on every pair, the held-out ones included, so
    with no deployed registry row behind them the fit is judged against the priors."""
    pairs = planted(3000)
    legacy, _ = engagement.fit([(agg, label) for _, agg, label in pairs])  # in-sample, as before
    with db.connect() as conn:
        ranking._deploy_weights(conn, legacy, 3000, 0.9, ranking._now(None))
        result = ranking.retrain(conn, pairs=pairs)
    assert result["auc"]["serving"] == result["auc"]["priors"]
    assert result["status"] == "deployed"


def test_a_diverged_fit_is_recorded_as_rejected_not_a_crash(monkeypatch):
    diverged = dict(TRUTH, link=float("nan"))
    monkeypatch.setattr(engagement, "fit", lambda rows: (diverged, {"n": len(rows), "positives": 1, "auc": None}))
    with db.connect() as conn:
        result = ranking.retrain(conn, pairs=planted(3000))
    assert result["status"] == "rejected" and result["reason"] == "weights_sane"
    (row,) = registry()
    assert row["weights"]["link"] is None and serving() == {}
    with db.connect() as conn, pytest.raises(ValueError, match="no usable weights"):
        ranking.rollback(conn, row["id"], pairs=planted(3000))


def test_the_registry_lists_newest_first():
    with db.connect() as conn:
        ranking.retrain(conn, pairs=planted(3000, seed=1))
        ranking.retrain(conn, pairs=planted(3000, seed=3, signal=False))
        listed = ranking.models(conn)
    assert [m["status"] for m in listed] == ["rejected", "deployed"]
    assert listed[0]["id"] > listed[1]["id"]
    assert set(listed[0]["auc"]) == {"candidate", "serving", "priors"}


def test_the_command_line_lists_the_registry(capsys):
    with db.connect() as conn:
        ranking.retrain(conn, pairs=planted(3000))
    assert ranking.main(["--models"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["models"]) == 1 and out["models"][0]["status"] == "deployed"


def test_the_nightly_pass_reports_the_model(monkeypatch):
    monkeypatch.setattr(ranking, "fit_pairs", lambda conn: planted(3000))
    with db.connect() as conn:
        summary = ranking.offline(conn)
        assert summary["model"]["status"] == "deployed" and summary["weights"] == "learned"
        quiet = ranking.offline(conn)
        assert quiet["model"]["reason"] == "no_new_data" and quiet["weights"] == "learned"
        forced = ranking.offline(conn, force_retrain=True)
        assert forced["model"]["trained"]


def test_pairs_come_from_the_signals_cut_at_the_decision(client, auth, make_events):
    going, seen = make_events(2, 3)
    for event_id, kind in ((going, "detail"), (seen, "impression")):
        response = client.post("/signals", headers=auth,
                               json={"signals": [{"event_id": event_id, "kind": kind, "surface": "deck"}]})
        assert response.status_code == 204, response.text
    assert client.post(f"/events/{going}/rsvp", headers=auth).status_code in (200, 201, 204)
    uid = client.get("/me", headers=auth).json()["id"]
    with db.connect() as conn:
        pairs = {key: (agg, label) for key, agg, label in ranking.fit_pairs(conn)}
    assert pairs[f"{uid}:{going}"][1] is True and pairs[f"{uid}:{going}"][0]["details"] == 1
    assert pairs[f"{uid}:{seen}"][1] is False and pairs[f"{uid}:{seen}"][0]["impressions"] == 1
    assert ranking.data_fingerprint(list((k, a, lab) for k, (a, lab) in pairs.items())) != ranking.data_fingerprint([])
