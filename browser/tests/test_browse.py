"""The one grounded call: what is sent, and what is made of the answer."""
import pytest

import browse
from conftest import candidate


def test_the_request_asks_for_web_search_and_a_schema(gateway):
    client, sent = gateway([[candidate("https://a.edu/events")]])

    browse.ask("Boston, MA", count=5, client=client)

    body = sent[0]
    assert body["tools"] == [{"type": "web_search"}]
    assert body["response_format"]["json_schema"]["name"] == "SourceCandidates"
    assert body["temperature"] == 1.0


def test_known_hosts_are_excluded_from_the_search(gateway):
    client, sent = gateway([[]])

    browse.ask("Boston, MA", count=5, exclude_domains=["news.harvard.edu"], client=client)

    assert sent[0]["tools"][0]["exclude_domains"] == ["news.harvard.edu"]


def test_preferences_reach_the_prompt(gateway):
    client, sent = gateway([[]])

    browse.ask("Boston, MA", count=5, prefer=["region:massachusetts"],
               avoid=["region:california"], client=client)

    prompt = sent[0]["messages"][-1]["content"]
    assert "massachusetts (region)" in prompt and "Favour" in prompt
    assert "california (region)" in prompt and "Avoid" in prompt


def test_an_exploring_round_names_no_preferences(gateway):
    client, sent = gateway([[]])

    browse.ask("Boston, MA", count=5, client=client)

    prompt = sent[0]["messages"][-1]["content"]
    assert "Favour" not in prompt and "Avoid" not in prompt


def test_the_system_turn_rules_out_single_events_and_archives(gateway):
    client, sent = gateway([[]])

    browse.ask("Boston, MA", count=5, client=client)

    system = sent[0]["messages"][0]["content"]
    assert "one single event" in system and "archive of past events" in system


def test_a_gateway_error_is_final(gateway, monkeypatch):
    """The gateway owns retries, so its 502 is permanent for this input."""
    import httpx
    client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(502, json={"detail": "upstream gave up"})))

    with pytest.raises(browse.BrowseError, match="502"):
        browse.ask("Boston, MA", count=5, client=client)


def test_an_answer_that_is_not_json_is_an_error():
    import httpx
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"role": "assistant", "content": "sorry, I cannot"}}]})))

    with pytest.raises(browse.BrowseError, match="not JSON"):
        browse.ask("Boston, MA", count=5, client=client)
