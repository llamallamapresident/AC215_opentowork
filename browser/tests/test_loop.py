"""The loop end to end: browse, review, and browse again knowing more."""
import json

import buffer
import config
import main
import tastes
from conftest import candidate


def a_round(monkeypatch, state, gateway, web, batches, brief="Boston, MA", size=10, explore=0.2):
    monkeypatch.setattr(config, "BUFFER_SIZE", size)
    monkeypatch.setattr(config, "BATCH_SIZE", size)
    monkeypatch.setattr(config, "EXPLORE_SHARE", explore)
    client, sent = gateway(batches)
    report = buffer.fill(state, brief, client=client, fetcher=web())
    return report, sent


def test_a_round_fills_the_buffer(monkeypatch, gateway, web):
    state = buffer.load()
    found = [candidate(f"https://a{i}.edu/events") for i in range(10)]
    report, _ = a_round(monkeypatch, state, gateway, web, [found[:2], found[2:]])

    assert report["added"] == 10
    assert len(state["buffer"]) == 10


def test_two_sites_on_one_host_become_one_candidate(monkeypatch, gateway, web):
    """A round must not spend the buffer on one organisation."""
    state = buffer.load()
    same = [candidate("https://a.edu/events"), candidate("https://a.edu/calendar")]
    report, _ = a_round(monkeypatch, state, gateway, web, [same, []])

    assert report["added"] == 1
    assert report["already_known"] == 1


def test_a_second_round_asks_only_for_what_is_missing(monkeypatch, gateway, web):
    state = buffer.load()
    first = [candidate(f"https://a{i}.edu/events") for i in range(10)]
    a_round(monkeypatch, state, gateway, web, [first, []])
    buffer.decide(state, state["buffer"][0]["id"], accepted=True)
    buffer.decide(state, state["buffer"][0]["id"], accepted=False)

    report, _ = a_round(monkeypatch, state, gateway, web, [[], []])

    assert report["wanted"] == 2, "eight are still waiting; only two are missing"


def test_a_decided_host_is_never_proposed_again(monkeypatch, gateway, web):
    state = buffer.load()
    a_round(monkeypatch, state, gateway, web, [[candidate("https://a.edu/events")], []])
    buffer.decide(state, state["buffer"][0]["id"], accepted=False, reason="past events only")

    report, sent = a_round(monkeypatch, state, gateway, web,
                           [[candidate("https://a.edu/events")], []])

    assert report["added"] == 0
    assert "a.edu" in sent[0]["tools"][0]["exclude_domains"]


def test_what_the_reviewer_keeps_steers_the_next_round(monkeypatch, gateway, web):
    """The worked example: refuse California, keep Massachusetts, and the next
    round asks for Massachusetts."""
    state = buffer.load()
    mixed = ([candidate(f"https://m{i}.edu/e", region="massachusetts") for i in range(6)]
             + [candidate(f"https://c{i}.edu/e", region="california") for i in range(4)])
    a_round(monkeypatch, state, gateway, web, [mixed, []])

    for waiting in list(state["buffer"]):
        buffer.decide(state, waiting["id"], accepted=waiting["region"] == "massachusetts")

    _, sent = a_round(monkeypatch, state, gateway, web, [[], []], explore=0.0)

    prompt = sent[0]["messages"][-1]["content"]
    assert "massachusetts (region)" in prompt and "Favour" in prompt
    assert "california (region)" in prompt and "Avoid" in prompt


def test_part_of_every_round_is_asked_without_preferences(monkeypatch, gateway, web):
    """Otherwise the loop converges on one region and stops discovering."""
    state = buffer.load()
    for i in range(9):
        tastes.record(state["counts"], candidate(f"https://m{i}.edu/e"), True)

    _, sent = a_round(monkeypatch, state, gateway, web, [[], []], size=10, explore=0.2)

    prompts = [body["messages"][-1]["content"] for body in sent]
    assert any("Favour" not in p for p in prompts), "no exploring batch was sent"
    assert any("Favour" in p for p in prompts), "no preferring batch was sent"


def test_an_unreachable_candidate_never_reaches_the_reviewer(monkeypatch, gateway, web):
    state = buffer.load()
    found = [candidate("https://real.edu/events"), candidate("https://invented.edu/events")]
    monkeypatch.setattr(config, "BUFFER_SIZE", 10)
    monkeypatch.setattr(config, "BATCH_SIZE", 10)
    client, _ = gateway([found, []])
    fetcher = web({"invented.edu": (404, "text/html", "no")})

    report = buffer.fill(state, "Boston, MA", client=client, fetcher=fetcher)

    assert report["added"] == 1 and report["unreachable"] == 1
    assert [c["url"] for c in state["buffer"]] == ["https://real.edu/events"]


def test_accepted_sites_export_as_crawler_seeds(monkeypatch, gateway, web, tmp_path):
    state = buffer.load()
    a_round(monkeypatch, state, gateway, web, [[candidate("https://keep.edu/events")], []])
    buffer.decide(state, state["buffer"][0]["id"], accepted=True)

    out = tmp_path / "seeds.json"
    message = main.export_seeds(state, out)

    seeds = json.loads(out.read_text())
    assert seeds["allowed_domains"] == ["keep.edu"]
    assert seeds["seeds"][0]["url"] == "https://keep.edu/events"
    assert "crawler" in message


def test_the_state_file_survives_a_round_trip(monkeypatch, gateway, web, tmp_path):
    state = buffer.load()
    a_round(monkeypatch, state, gateway, web, [[candidate("https://a.edu/events")], []])
    path = tmp_path / "state.json"
    buffer.save(state, path)

    assert buffer.load(path)["buffer"] == state["buffer"]


def test_exploring_still_honours_a_refusal(monkeypatch, gateway, web):
    """Exploration aims at what is unknown, not at a no already given.

    Without this, a region the reviewer has rejected ten times keeps coming
    back through the exploring share of every round.
    """
    state = buffer.load()
    for i in range(6):
        tastes.record(state["counts"], candidate(f"https://m{i}.edu/e", region="massachusetts"), True)
    for i in range(6):
        tastes.record(state["counts"], candidate(f"https://c{i}.edu/e", region="california"), False)

    _, sent = a_round(monkeypatch, state, gateway, web, [[], []], size=10, explore=0.2)

    explorers = [b["messages"][-1]["content"] for b in sent if "Favour" not in b["messages"][-1]["content"]]
    assert explorers, "no exploring batch was sent"
    for prompt in explorers:
        assert "california (region)" in prompt, "the exploring batch forgot the refusal"
        assert "massachusetts (region)" not in prompt, "the exploring batch should not prefer"
