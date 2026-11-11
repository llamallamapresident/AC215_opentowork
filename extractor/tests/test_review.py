"""review.py: listing, accepting and rejecting proposals in pending/."""
import json
from datetime import datetime, timezone

import pytest

import review

SOURCES = """# Sources

## Active

| source_id | Site | Platform | parse | Endpoint the extractor calls | Default category | Volume (60–90 days) |
|---|---|---|---|---|---|---|
| `harvard_seas` | [SEAS events](https://events.seas.harvard.edu/) | Localist | `localist` | `/api/2/events` | academic | ~50 |

Notes about the active sources.

## Candidates

| Suggested source_id | Site | Platform | Best method | Status |
|---|---|---|---|---|
| `harvard_gsas` | [Griffin GSAS](https://gsas.harvard.edu/calendar) | Drupal | `llm` | Works |
| `harvard_bkc` | [Berkman Klein Center](https://cyber.harvard.edu/events) | Drupal | `llm` | Works |

## Adding a source
"""

SEAS = {"source_id": "harvard_seas", "name": "SEAS", "url": "https://events.seas.harvard.edu/", "kind": "html",
        "geo_hint": None, "discovered_at": "2026-10-15T00:00:00Z", "parse": "localist",
        "timezone": "America/New_York", "category": "academic"}


def proposal(action, **target):
    t = {"source_id": "harvard_gsas", "name": "Griffin GSAS", "url": "https://gsas.harvard.edu/calendar",
         "kind": "html", "geo_hint": None, "discovered_at": "2026-11-11T00:00:00Z", "parse": "llm",
         "timezone": "America/New_York", "category": "academic"}
    t.update(target)
    return {"action": action, "generated_at": "2026-11-11T12:00:00+00:00", "target": t,
            "trial": {"accepted": 12, "rejected": 1}, "warnings": [], "notes": [],
            "crawled_url": "https://gsas.harvard.edu/calendar"}


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "pending").mkdir()
    (tmp_path / "targets.json").write_text(json.dumps([SEAS], indent=2) + "\n", encoding="utf-8")
    (tmp_path / "SOURCES.md").write_text(SOURCES, encoding="utf-8")
    return tmp_path


def put(repo, p):
    (repo / "pending" / f"{p['target']['source_id']}.json").write_text(json.dumps(p), encoding="utf-8")


def accept(repo, sid):
    return review.accept(sid, pending_dir=repo / "pending", targets_path=repo / "targets.json",
                         sources_md=repo / "SOURCES.md")


def test_listing(repo):
    assert "nothing pending" in review.listing(repo / "pending")
    put(repo, proposal("add"))
    out = review.listing(repo / "pending")
    assert "harvard_gsas" in out and "12 accepted / 1 rejected" in out


def test_accept_an_add(repo):
    put(repo, proposal("add"))
    out = accept(repo, "harvard_gsas")
    targets = json.loads((repo / "targets.json").read_text(encoding="utf-8"))
    assert [t["source_id"] for t in targets] == ["harvard_seas", "harvard_gsas"]
    assert not (repo / "pending" / "harvard_gsas.json").exists()
    md = (repo / "SOURCES.md").read_text(encoding="utf-8")
    active, candidates = md.split("## Candidates")
    assert "| `harvard_gsas` | [Griffin GSAS](https://gsas.harvard.edu/calendar) |" in active
    assert "12 in trial" in active
    assert "harvard_gsas" not in candidates and "harvard_bkc" in candidates   # moved out, others kept
    assert active.index("harvard_gsas") < active.index("Notes about")        # inside the table
    assert "removed from Candidates" in out


def test_accept_a_fix_replaces_the_entry_and_its_row(repo):
    put(repo, proposal("fix", source_id="harvard_seas", name="SEAS", url="https://events.seas.harvard.edu/",
                       parse="jsonld"))
    accept(repo, "harvard_seas")
    targets = json.loads((repo / "targets.json").read_text(encoding="utf-8"))
    assert len(targets) == 1 and targets[0]["parse"] == "jsonld"
    md = (repo / "SOURCES.md").read_text(encoding="utf-8")
    assert md.count("`harvard_seas`") == 1 and "`jsonld`" in md


def test_an_add_for_an_existing_source_is_refused(repo):
    put(repo, proposal("add", source_id="harvard_seas"))
    with pytest.raises(review.ReviewError, match="already in"):
        accept(repo, "harvard_seas")
    assert (repo / "pending" / "harvard_seas.json").exists()       # nothing changed


def test_an_invalid_target_is_refused(repo):
    put(repo, proposal("add", parse="magic"))
    with pytest.raises(review.ReviewError, match="target.schema.json"):
        accept(repo, "harvard_gsas")
    assert json.loads((repo / "targets.json").read_text(encoding="utf-8")) == [SEAS]


def test_reject_records_why_and_the_hosts(repo):
    put(repo, proposal("add", source_id="harvard_bkc", url="https://cyber.harvard.edu/events"))
    rejected = repo / "rejected.json"
    with pytest.raises(review.ReviewError, match="--reason"):
        review.reject("harvard_bkc", " ", pending_dir=repo / "pending", rejected_file=rejected)
    review.reject("harvard_bkc", "past events mixed in", pending_dir=repo / "pending", rejected_file=rejected,
                  now=datetime(2026, 11, 11, tzinfo=timezone.utc))
    entries = json.loads(rejected.read_text(encoding="utf-8"))
    assert entries[0]["reason"] == "past events mixed in"
    assert set(entries[0]["hosts"]) == {"cyber.harvard.edu", "gsas.harvard.edu"}   # target and crawled page
    assert review.rejected_hosts(rejected) == {"cyber.harvard.edu", "gsas.harvard.edu"}
    assert not (repo / "pending" / "harvard_bkc.json").exists()


def test_unknown_proposal(repo):
    with pytest.raises(review.ReviewError, match="no proposal"):
        accept(repo, "harvard_nope")
