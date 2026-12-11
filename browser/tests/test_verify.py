"""Nothing the model invented reaches the buffer."""
import httpx

import verify
from conftest import candidate

OK = (200, "text/html", "<html>" + "upcoming events " * 60 + "</html>")


def test_a_live_page_is_kept(web):
    kept, dropped = verify.verify_all([candidate("https://real.edu/events")], client=web())
    assert len(kept) == 1 and dropped == []


def test_an_invented_host_is_dropped(web):
    """The whole defence against a hallucinated URL: fetch it."""
    import httpx

    def refuse(request):
        raise httpx.ConnectError("no such host")

    client = httpx.Client(transport=httpx.MockTransport(refuse))
    kept, dropped = verify.verify_all([candidate("https://invented.edu/events")], client=client)

    assert kept == []
    assert "could not be fetched" in dropped[0]["dropped_because"]


def test_a_404_is_dropped(web):
    client = web({"gone.edu": (404, "text/html", "not found")})
    kept, dropped = verify.verify_all([candidate("https://gone.edu/events")], client=client)
    assert kept == [] and "404" in dropped[0]["dropped_because"]


def test_a_pdf_is_not_a_listing_page(web):
    client = web({"files.edu": (200, "application/pdf", "%PDF-1.4")})
    kept, dropped = verify.verify_all([candidate("https://files.edu/events.pdf")], client=client)
    assert kept == [] and "not a web page" in dropped[0]["dropped_because"]


def test_a_login_wall_is_dropped(web):
    client = web({"portal.edu": (200, "text/html", "<html>Please sign in to continue" + "x" * 600)})
    kept, dropped = verify.verify_all([candidate("https://portal.edu/events")], client=client)
    assert kept == [] and "closed to us" in dropped[0]["dropped_because"]


def test_a_url_that_is_not_a_url_never_leaves_the_process(web):
    kept, dropped = verify.verify_all([candidate("not a url at all")], client=web())
    assert kept == [] and dropped[0]["dropped_because"] == "not an http(s) URL"


def test_www_and_bare_are_one_host():
    """A site reached both ways is one site, so one copy reaches the buffer."""
    assert verify.host("https://www.thebostoncalendar.com/events") == "thebostoncalendar.com"
    assert verify.host("https://thebostoncalendar.com/") == "thebostoncalendar.com"
    assert verify.host("https://www.bpl.org") == verify.host("https://bpl.org")
    # A host that merely starts with those letters is untouched.
    assert verify.host("https://wwwipedia.org") == "wwwipedia.org"


def test_a_redirect_is_followed_and_its_landing_url_kept():
    """A grounded answer sometimes returns Google's redirect wrapper.

    Accepting it would put vertexaisearch.cloud.google.com into the crawler's
    allowed_domains. What matters is where the fetch landed.
    """
    page = "<html>" + "upcoming events " * 60 + "</html>"

    def handler(request):
        if request.url.host == "vertexaisearch.cloud.google.com":
            return httpx.Response(302, headers={"location": "https://events.example.edu/calendar"})
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    wrapper = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZxYQ"
    kept, dropped = verify.verify_all([{"url": wrapper, "name": "Example"}], client=client)

    assert not dropped
    assert kept[0]["url"] == "https://events.example.edu/calendar"
    assert verify.host(kept[0]["url"]) == "events.example.edu"
