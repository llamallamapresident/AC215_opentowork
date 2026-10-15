"""Finding a listing's next page (parsers/paging.py), and the pipeline following it."""
import json

import httpx

from conftest import load
from parsers.paging import next_page_url
from pipeline import run_target
from test_llm_pipeline import PAGE_URL, TARGET, FakeServices, make_ctx, model_events  # noqa: F401  (make_ctx is a fixture)


def test_rel_next_wins():
    html = '<a href="?page=7">7</a><a href="?page=1" rel="next">next</a>'
    assert next_page_url(html, "https://www.hks.harvard.edu/more/events") == "https://www.hks.harvard.edu/more/events?page=1"
    assert next_page_url('<link rel="next" href="/events/page/3/">', PAGE_URL + "page/2/") == PAGE_URL + "page/3/"


def test_numbered_pager_without_rel_next():
    # Career Services: page links only, no rel="next".
    pager = "".join(f'<a class="page-numbers" href="{PAGE_URL}page/{n}/">{n}</a>' for n in (1, 2, 3, 17))
    assert next_page_url(pager, PAGE_URL) == PAGE_URL + "page/2/"
    assert next_page_url(pager, PAGE_URL + "page/2/") == PAGE_URL + "page/3/"
    assert next_page_url(pager, PAGE_URL + "page/17/") is None
    # Zero-based query pagers: after the unnumbered first page comes ?page=1.
    assert next_page_url('<a href="/e?page=1">2</a>', "https://x.edu/e") == "https://x.edu/e?page=1"
    assert next_page_url('<a href="/e?page=2&sort=asc">3</a>', "https://x.edu/e?sort=asc&page=1") == "https://x.edu/e?page=2&sort=asc"


def test_saved_career_services_page_points_at_page_two():
    assert next_page_url(load("career_services.html"), PAGE_URL) == PAGE_URL + "page/2/"


def test_no_pager_means_one_page():
    assert next_page_url("<p>Events</p><a href='/other/page/2/'>x</a>", PAGE_URL) is None


PAGE_2 = PAGE_URL + "page/2/"
PATHWAYS = "Pathways to Law School Panel"


class TwoPages(FakeServices):
    """Page 2 holds one more event; page 3 does not exist."""

    def __init__(self, fail_page_2_model=False):
        super().__init__()
        self.fail_page_2_model = fail_page_2_model

    def __call__(self, request):
        url = str(request.url)
        if url == PAGE_2:
            return httpx.Response(200, text=(
                f"<html><body><main><h3>{PATHWAYS}</h3><p>Thursday, October 15, 2026, 6pm - 7pm, Virtual</p>"
                f'<a class="page-numbers" href="{PAGE_URL}page/3/">3</a></main></body></html>'))
        if url.endswith("/v1/chat/completions") and PATHWAYS in request.content.decode():
            self.llm_calls += 1
            if self.fail_page_2_model:
                return httpx.Response(502, json={"detail": "gave up"})
            event = dict(model_events()[0], title=PATHWAYS, start_local="2026-10-15T18:00",
                         end_local="2026-10-15T19:00", event_url=None)
            return httpx.Response(200, headers={"X-Yardbird-Retries": "0"}, json={
                "choices": [{"message": {"role": "assistant", "content": json.dumps({"events": [event]})}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            })
        return super().__call__(request)


def test_llm_target_reads_every_page(make_ctx):
    services = TwoPages()
    result = run_target(TARGET, make_ctx(services))
    assert result.status == "ok", result.detail
    assert services.llm_calls == 2
    assert PATHWAYS in {e["title"] for e in services.posted}
    assert result.accepted == 3 and result.prompt_tokens == 1100
    assert "2 pages" in result.detail and "stopped at page 3" in result.detail


def test_a_later_page_failing_keeps_the_earlier_ones(make_ctx):
    services = TwoPages(fail_page_2_model=True)
    result = run_target(TARGET, make_ctx(services))
    assert result.status == "ok"
    assert result.accepted == 2 and PATHWAYS not in {e["title"] for e in services.posted}
    assert "stopped at page 2" in result.detail and "502" in result.detail
