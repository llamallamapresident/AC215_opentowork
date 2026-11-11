"""Pages that fight back: pop-ups, broken HTML, lists built in JavaScript.

The text cleaner (parsers/llm.prepare) on static HTML, and the renderer
(render.py) in a real headless browser when Playwright is installed.
"""
import pytest

from parsers import llm

EVENTS = "".join(f"<article><h3>Talk {i}</h3><p>Nov {10 + i}, 2026, 4:00 PM, Sever Hall</p></article>"
                 for i in range(3))


# -- the text cleaner -----------------------------------------------------------------

def test_an_unclosed_nav_does_not_swallow_the_page():
    # GSE's events page (2026-11-11): the menu's <nav> was never closed, so a parser
    # nests the whole page inside it. Dropping it left 0 characters.
    page = f"<html><body><nav><ul><li><a href='/a'>About</a></li></ul><main>{EVENTS}</main></body></html>"
    text = llm.prepare(page, "https://x.edu/events").text
    assert "Talk 0" in text and "Talk 2" in text


def test_a_hidden_menu_holding_the_page_is_unwrapped():
    filler = "Programs and research news. " * 40
    page = (f"<html><body><section aria-hidden='true' class='c-modal'><a href='/m'>Menu</a>"
            f"<div>{filler}{EVENTS}</div></section></body></html>")
    assert "Talk 1" in llm.prepare(page, "https://x.edu/events").text


def test_a_real_menu_is_still_dropped():
    page = f"<html><body><nav><a href='/a'>About us</a></nav><main>{EVENTS * 3}</main></body></html>"
    assert "About us" not in llm.prepare(page, "https://x.edu/events").text


def test_cookie_banners_and_newsletter_popups_are_not_read():
    page = (f"<html><body class='cookies-accepted'><main>{EVENTS}</main>"
            "<div id='onetrust-consent-sdk'><p>We use cookies to improve your experience.</p></div>"
            "<div class='cookie-notice'><p>This site uses cookies. Accept or manage preferences.</p></div>"
            "<div role='dialog'><h2>Subscribe to our newsletter</h2><p>Get e-mail updates.</p></div>"
            "</body></html>")
    text = llm.prepare(page, "https://x.edu/events").text
    assert "Talk 2" in text                                   # <body class=cookies-accepted> kept
    assert "cookies" not in text.lower() and "newsletter" not in text.lower()


def test_an_events_own_dialog_is_kept():
    page = (f"<html><body><main>{EVENTS}</main><div role='dialog'><h2>Data Privacy Law Seminar</h2>"
            "<p>Dec 3, 2026, Langdell Hall</p></div></body></html>")
    assert "Data Privacy Law Seminar" in llm.prepare(page, "https://x.edu/events").text


# -- the renderer, in a real browser ------------------------------------------------------

PAGE = """<!doctype html><html><head><style>
  .overlay { position: fixed; inset: 0; background: rgba(0,0,0,.6); z-index: 1000; }
</style></head><body>
<main><h1>Events</h1><div id="list"></div><button id="more">Load more</button></main>
<div id="cookie-banner" class="cookie-banner">We use cookies.
  <button id="accept">Accept all</button><button id="reject">Reject all</button></div>
<div role="dialog" class="newsletter"><p>Subscribe to our newsletter!</p>
  <button aria-label="Close" id="close">×</button></div>
<div class="overlay" id="promo">Promo</div>
<script>
  window.consent = null;
  document.getElementById('accept').onclick = () => { window.consent = 'accepted'; };
  document.getElementById('reject').onclick = () => {
    window.consent = 'rejected'; document.getElementById('cookie-banner').remove(); };
  document.getElementById('close').onclick = () => document.querySelector('.newsletter').remove();
  let shown = 0;
  function add(n) { for (let i = 0; i < n; i++, shown++) {
    const d = document.createElement('div');
    d.textContent = 'Talk ' + shown + ', Nov ' + (10 + shown % 18) + ', 2026';
    document.getElementById('list').appendChild(d); } }
  setTimeout(() => add(5), 50);                      // the list arrives after load
  document.getElementById('more').onclick = () => { add(5); if (shown >= 15) document.getElementById('more').remove(); };
</script></body></html>"""


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        p = sync_api.sync_playwright().start()
        b = p.chromium.launch()
    except Exception as exc:  # the package without its browser download
        pytest.skip(f"no Chromium for Playwright: {exc}")
    yield b
    b.close()
    p.stop()


def test_render_refuses_cookies_closes_popups_and_loads_more(browser, tmp_path):
    import render
    path = tmp_path / "events.html"
    path.write_text(PAGE, encoding="utf-8")
    page, _ = render.render(browser, path.as_uri(), max_more=3)
    assert "Talk 14" in page.html                            # 5 at load + 2 × 5 from "Load more"
    assert "refused cookies" in page.actions
    assert "closed a pop-up" in page.actions
    assert any("overlay" in a for a in page.actions)
    assert any("load more" in a for a in page.actions)
    assert 'id="promo"' not in page.html and 'class="newsletter"' not in page.html
    assert 'id="cookie-banner"' not in page.html


def test_render_never_accepts_cookies(browser, tmp_path):
    import render
    # Only an "Accept" button: the banner is removed instead of accepted.
    only_accept = PAGE.replace('<button id="reject">Reject all</button>', "")
    path = tmp_path / "accept.html"
    path.write_text(only_accept, encoding="utf-8")
    context = browser.new_context()
    page = context.new_page()
    page.goto(path.as_uri())
    actions = []
    render.clear_popups(page, actions)
    assert page.evaluate("window.consent") is None           # never pressed
    assert any("removed" in a and "cookie banner" in a for a in actions)
    context.close()
