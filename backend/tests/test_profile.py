"""The stated preferences: GET/PUT /me/profile (contracts/profile.schema.json v2) and
`onboarded` on GET /me.

A profile is picks only: what the user wants more of and, in each field's less_ twin,
what they want less of. How the picks move the ranking is the ranking's own suite
(tests/test_stated.py); here a save only has to reach ranking.profile_changed, inside
its savepoint, and leave the stored totals consistent.

Needs Postgres like the rest of the suite.
"""
import json
import logging
import uuid

import pytest

from app import db, main, ranking

PROFILE = {
    "categories": ["arts", "social"],
    "subcategories": ["film-screening", "games-trivia"],
    "tags": ["undergrads", "evening", "free", "food-provided"],
    "sources": ["harvard_gazette"],
    "less_categories": ["career"],
    "less_subcategories": ["thesis-defense"],
    "less_tags": ["morning", "registration-required"],
    "less_sources": ["harvard_hbs"],
}
# Profile v1's free text, which PUT drops for one release instead of refusing.
RETIRED = {
    "about": "Junior in the College.",
    "interests": ["jazz", "trivia nights"],
    "looking_for": "People to go to concerts with.",
    "avoid": ["8am lectures"],
    "availability": "Weeknights after six.",
}


def user_id(client, auth):
    return client.get("/me", headers=auth).json()["id"]


def put(client, auth, body):
    return client.put("/me/profile", json=body, headers=auth)


def saved(client, auth):
    return client.get("/me/profile", headers=auth).json()


def onboarded(client, auth):
    return client.get("/me", headers=auth).json()["onboarded"]


# -- saving and reading ---------------------------------------------------------------------

def test_a_new_account_has_no_profile_and_is_not_onboarded(client, auth):
    assert onboarded(client, auth) is False
    assert saved(client, auth) == {}


def test_put_replaces_the_profile_and_marks_the_account_onboarded(client, auth):
    response = put(client, auth, PROFILE)
    assert response.status_code == 200, response.text
    assert response.json() == PROFILE
    assert saved(client, auth) == PROFILE
    assert onboarded(client, auth) is True
    # PUT replaces: {} (what Skip sends) clears it, and the account stays onboarded.
    assert put(client, auth, {}).json() == {}
    assert saved(client, auth) == {}
    assert onboarded(client, auth) is True


@pytest.mark.parametrize("body", [
    {"less_categories": ["career"]},                                     # less of, and nothing more of
    {"tags": ["morning", "weekend"], "less_tags": ["evening"]},          # timing tags (taxonomy v2)
    {"subcategories": ["career-fair"], "less_categories": ["career"]},   # related, but not the same value
    {"sources": ["harvard_seas"], "less_sources": ["harvard_hbs"]},
])
def test_valid_profiles_are_stored_as_sent(client, auth, body):
    assert put(client, auth, body).json() == body
    assert saved(client, auth) == body


def test_every_fixture_profile_saves_as_written(client, auth):
    """contracts/fixtures/profiles.json is the contract's own example set."""
    fixtures = json.loads((main.CONTRACTS_DIR / "fixtures" / "profiles.json").read_text(encoding="utf-8"))
    for profile in fixtures:
        response = put(client, auth, profile)
        assert response.status_code == 200, (profile, response.text)
        assert response.json() == profile


def test_unknown_sources_are_kept(client, auth):
    """Targets come and go: an id that is not one today is stored and ignored, never refused."""
    body = {"sources": ["harvard_hsph"], "less_sources": ["harvard_kempner"]}
    assert put(client, auth, body).json() == body


def test_profiles_are_per_account(client, auth):
    put(client, auth, {"categories": ["arts"]})
    other = f"other-{uuid.uuid4().hex[:12]}@example.com"
    token = client.post("/auth/register", json={
        "email": other, "username": other.split("@")[0].replace("-", "")[:20],
        "password": "a-good-password"}).json()["token"]
    other_auth = {"Authorization": f"Bearer {token}"}
    assert saved(client, other_auth) == {}
    assert onboarded(client, other_auth) is False


def test_the_profile_needs_a_token(client):
    assert client.get("/me/profile").status_code == 401
    assert client.put("/me/profile", json={}).status_code == 401


# -- what is refused --------------------------------------------------------------------------

@pytest.mark.parametrize("body, where", [
    ({"nickname": "x"}, "nickname"),                                   # not in the schema
    ({"tags": ["free-food"]}, "tags"),                                 # the extractor's word, not the taxonomy's
    ({"categories": ["film-screening"]}, "categories"),                # a subcategory: wrong kind
    ({"subcategories": ["arts"]}, "subcategories"),                    # a category: wrong kind
    ({"tags": ["arts"]}, "tags"),                                      # a category among the general tags
    ({"less_categories": ["film-screening"]}, "less_categories"),      # a less_ list holds its twin's kind
    ({"less_subcategories": ["career"]}, "less_subcategories"),
    ({"less_tags": ["career-fair"]}, "less_tags"),
    ({"less_tags": ["no-such-tag"]}, "less_tags"),                     # not in the taxonomy at all
    ({"categories": "arts"}, "categories"),                            # a string, not a list
    ({"sources": ["a", "a"]}, "sources"),                              # uniqueItems
    ({"less_categories": ["arts", "arts"]}, "less_categories"),        # uniqueItems on a less_ list too
    ({"less_sources": ["Harvard SEAS"]}, "less_sources"),              # not a source id
    ({"less_subcategories": [f"sub-{i}" for i in range(21)]}, "less_subcategories"),  # maxItems 20
])
def test_put_answers_422_and_stores_nothing(client, auth, body, where):
    response = put(client, auth, body)
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert any(where in [str(part) for part in err["path"]] for err in detail), detail
    assert saved(client, auth) == {}
    assert onboarded(client, auth) is False


def test_a_body_that_is_not_an_object_is_422(client, auth):
    assert client.put("/me/profile", json=["arts"], headers=auth).status_code == 422


# One value per field, and another of the same kind to put before it in the less_ list,
# so the path's index is pinned too. An id that is not a target conflicts all the same.
TWINS = {
    "categories": ("career", "arts"),
    "subcategories": ("career-fair", "film-screening"),
    "tags": ("morning", "evening"),
    "sources": ("harvard_hsph", "harvard_seas"),
}


@pytest.mark.parametrize("field", list(TWINS))
def test_a_value_in_a_field_and_its_less_twin_is_422(client, auth, field):
    value, other = TWINS[field]
    twin = f"less_{field}"
    response = put(client, auth, {field: [value], twin: [other, value]})
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == [
        {"path": [twin, 1], "message": f"'{value}' is in both {field} and {twin}"}]
    assert saved(client, auth) == {}
    assert onboarded(client, auth) is False


def test_the_conflict_reads_as_the_contract_says(client, auth):
    response = put(client, auth, {"categories": ["career"], "less_categories": ["career"]})
    assert response.json() == {"detail": [
        {"path": ["less_categories", 0], "message": "'career' is in both categories and less_categories"}]}


def test_every_problem_is_listed_at_once(client, auth):
    body = {"categories": ["career", "arts"], "less_categories": ["arts", "career"], "less_tags": ["career-fair"]}
    detail = put(client, auth, body).json()["detail"]
    assert sorted(tuple(err["path"]) for err in detail) == [
        ("less_categories", 0), ("less_categories", 1), ("less_tags", 0)]


# -- the retired text fields ------------------------------------------------------------------

def test_retired_text_fields_are_dropped_not_refused(client, auth):
    """A browser still running the old form keeps working for one release: its text is
    dropped, its picks are saved, and the answer is what was stored."""
    response = put(client, auth, {**PROFILE, **RETIRED})
    assert response.status_code == 200, response.text
    assert response.json() == PROFILE
    assert saved(client, auth) == PROFILE
    assert onboarded(client, auth) is True


def test_retired_fields_are_dropped_before_validation(client, auth):
    """Whatever the old form put in them, too long or the wrong type, cannot fail a save."""
    body = {"categories": ["arts"], "about": "x" * 1000, "interests": "not a list", "availability": 7}
    assert put(client, auth, body).json() == {"categories": ["arts"]}


def test_text_alone_saves_an_empty_profile(client, auth):
    """The old form's Skip with only words filled in: stored as {}, and onboarded."""
    assert put(client, auth, RETIRED).json() == {}
    assert onboarded(client, auth) is True


def test_the_log_counts_the_retired_fields_and_never_holds_their_words(client, auth, caplog):
    with caplog.at_level(logging.INFO, logger="yardbird.backend"):
        put(client, auth, {**PROFILE, **RETIRED})
    messages = [record.getMessage() for record in caplog.records]
    assert sum(" dropped 5 retired " in m for m in messages) == 1, messages
    everything = "\n".join(messages)
    for words in ("Junior", "jazz", "concerts", "8am", "six"):
        assert words not in everything


# -- the ranking hears about it -----------------------------------------------------------------

def test_a_save_reaches_the_ranking_and_a_refusal_does_not(client, auth, monkeypatch):
    calls = []
    monkeypatch.setattr(ranking, "profile_changed", lambda conn, uid, now: calls.append((uid, now)))
    uid = user_id(client, auth)
    put(client, auth, PROFILE)
    assert [called for called, _ in calls] == [uid]
    with db.connect() as conn:
        stored_at = conn.execute("SELECT profile_at FROM users WHERE id = %s", (uid,)).fetchone()["profile_at"]
    assert calls[0][1] == stored_at, "the ranking is told the save's own time"
    put(client, auth, {"categories": ["career"], "less_categories": ["career"]})
    assert len(calls) == 1, "a refused save changed nothing, so nothing is said"


def test_a_ranking_failure_never_loses_the_save(client, auth, monkeypatch, caplog):
    """profile_changed runs in a savepoint: its half-done work is rolled back and
    logged, and the profile and the onboarded mark stay."""
    def broken(conn, uid, now):
        conn.execute("UPDATE users SET onboarded_at = NULL WHERE id = %s", (uid,))
        raise RuntimeError("a ranking bug")

    monkeypatch.setattr(ranking, "profile_changed", broken)
    with caplog.at_level(logging.ERROR, logger="yardbird.backend"):
        response = put(client, auth, PROFILE)
    assert response.status_code == 200 and response.json() == PROFILE
    assert saved(client, auth) == PROFILE
    assert onboarded(client, auth) is True, "only the ranking's own writes were undone"
    assert any("--rebuild" in record.getMessage() for record in caplog.records)


def test_a_save_leaves_the_stored_totals_consistent(client, auth):
    """Whatever the ranking makes of the picks, after a save its stored totals equal a
    rebuild from the user's history (what `python -m app.ranking --check` verifies)."""
    uid = user_id(client, auth)
    for body in (PROFILE, {"less_categories": ["career"]}, {}):
        assert put(client, auth, body).status_code == 200
        with db.connect() as conn:
            assert ranking.check(conn, uid)["ok"], body
