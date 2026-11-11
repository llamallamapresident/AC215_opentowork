"""Render a page in a headless browser, for sites that build their event list in JavaScript.

Used by fetch.py for targets with "fetch": "playwright", and by discover.py to
check whether a page that looks empty to a plain request has events once rendered.

What a real visitor's browser does before the list is readable, done for the bot:

    1. load the page without images, fonts or media (the DOM keeps every <img src>,
       which is all the extractor reads), then wait for the network to go quiet
    2. get pop-ups out of the way:
         - cookie and consent banners: press the banner's own "Reject" /
           "Necessary only" / "Decline" button, or its close button. Never
           "Accept": a bot does not consent on anyone's behalf. If no such button
           exists, the banner is removed from the page, which consents to nothing.
         - newsletter and promo modals: their close button, then Escape
         - whatever still covers the page (a fixed overlay over most of the
           viewport) is removed, and the page's scroll lock released
    3. reveal the rest of the list: scroll to the bottom until the page stops
       growing (infinite scroll), and press a "Load more" / "Show more events"
       button, up to PLAYWRIGHT_MAX_MORE times each
    4. return the final URL, the rendered HTML, and a note of what was done

Every step is bounded and tolerant: a selector that is not there, or a click that
fails, is skipped. The page's own text is never changed, only overlays removed.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import config

log = logging.getLogger("extractor")

# Consent platforms' own refuse buttons (OneTrust, Cookiebot, TrustArc, Osano, CookieYes, Termly).
CONSENT_REFUSE = [
    "#onetrust-reject-all-handler",
    "#CybotCookiebotDialogBodyButtonDecline",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinDeclineAll",
    "#truste-consent-required",
    ".osano-cm-denyAll",
    ".cky-btn-reject",
    "[data-tid='banner-decline']",
]
CONSENT_CLOSE = [
    "#onetrust-close-btn-container button",
    ".onetrust-close-btn-handler",
    "#truste-consent-close",
    ".osano-cm-dialog__close",
    ".cky-banner-btn-close",
    ".cc-dismiss",
]
# Banners and consent overlays to remove when nothing can be pressed.
CONSENT_CONTAINERS = [
    "#onetrust-consent-sdk", "#CybotCookiebotDialog", "#truste-consent-track", ".osano-cm-window",
    ".cky-consent-container", "#termly-code-snippet-support", ".cc-window", "#cookie-law-info-bar",
    "#cookie-notice", "#cookie-banner", ".cookie-banner", "#gdpr-cookie-message", ".cookie-consent",
]
# Button text, read case-insensitively from the button's own label.
REFUSE_TEXT = re.compile(r"^\s*(reject( all)?( cookies)?|decline( all)?|deny( all)?|necessary( cookies)? only|"
                         r"only (strictly )?necessary( cookies)?|use necessary cookies only|refuse( all)?|"
                         r"no,? thanks)\s*$", re.I)
CLOSE_TEXT = re.compile(r"^\s*(close|dismiss|no,? thanks|not now|maybe later|skip|×|✕|x)\s*$", re.I)
MORE_TEXT = re.compile(r"^\s*((load|show|view|see) (more|all)( events| results)?|more events|next events)\s*$",
                       re.I)
_MODAL = "[role='dialog'], [aria-modal='true'], .modal.show, .modal.in, .modal.is-open, .popup.is-open"
# Where a consent banner's buttons live: a "Decline" outside these is never pressed.
_BANNER = ("[id*='cookie' i], [class*='cookie' i], [id*='consent' i], [class*='consent' i], "
           "[id*='gdpr' i], [class*='gdpr' i], [id*='privacy-banner' i], " + _MODAL)
# What a pop-up says, so an event's own dialog (some listings open events in one) is left alone.
_POPUP_WORDS = re.compile(r"cookie|consent|privacy|newsletter|subscribe|sign up|e-?mail updates|gdpr|"
                          r"donate|survey|feedback", re.I)

# Remove fixed or sticky elements that cover most of the viewport and are not the
# page's main content, then release a scroll lock. Returns how many were removed.
_UNCOVER_JS = """
() => {
  const vw = window.innerWidth, vh = window.innerHeight;
  let removed = 0;
  for (const el of Array.from(document.querySelectorAll('body *'))) {
    const style = getComputedStyle(el);
    if (style.position !== 'fixed' && style.position !== 'sticky') continue;
    if (el.closest('main, article, [role=main]')) continue;
    const r = el.getBoundingClientRect();
    const covers = r.width * r.height >= 0.3 * vw * vh;
    const z = parseInt(style.zIndex || '0', 10) || 0;
    if (covers && z >= 10) { el.remove(); removed++; }
  }
  for (const el of [document.documentElement, document.body]) {
    if (getComputedStyle(el).overflow === 'hidden') el.style.setProperty('overflow', 'auto', 'important');
    el.classList.remove('modal-open', 'no-scroll', 'noscroll', 'overflow-hidden');
  }
  return removed;
}
"""


@dataclass
class Rendered:
    url: str
    html: str
    actions: list[str] = field(default_factory=list)


def render(browser, url: str, *, user_agent: str = config.USER_AGENT,
           timeout_s: float = config.FETCH_TIMEOUT_S, max_more: int | None = None) -> tuple[Rendered, int | None]:
    """Render url in a new page of `browser` (a Playwright Browser). Returns the page and its HTTP status."""
    max_more = config.PLAYWRIGHT_MAX_MORE if max_more is None else max_more
    context = browser.new_context(user_agent=user_agent, viewport={"width": 1280, "height": 900},
                                  locale="en-US", java_script_enabled=True)
    context.route("**/*", _skip_heavy)
    page = context.new_page()
    page.set_default_timeout(5000)
    actions: list[str] = []
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_s * 1000)
        status = response.status if response is not None else None
        _quiet(page)
        clear_popups(page, actions)
        reveal(page, actions, max_more)
        clear_popups(page, actions)          # a banner that appeared late, or after a click
        return Rendered(page.url, page.content(), actions), status
    finally:
        context.close()


def _skip_heavy(route) -> None:
    if route.request.resource_type in ("image", "media", "font"):
        route.abort()
    else:
        route.continue_()


def _quiet(page, ms: int = 8000) -> None:
    """Wait for the network to go quiet, but not forever: some pages poll."""
    try:
        page.wait_for_load_state("networkidle", timeout=ms)
    except Exception:  # Playwright's TimeoutError; the page is usable anyway
        pass


def clear_popups(page, actions: list[str]) -> None:
    # 1. Consent banners: refuse, else close.
    if _click_first(page, CONSENT_REFUSE, actions, "refused cookies"):
        pass
    elif _click_text(page, "button, [role=button], a", REFUSE_TEXT, actions, "refused cookies",
                     scope=_BANNER):
        pass
    elif _click_first(page, CONSENT_CLOSE, actions, "closed the cookie banner"):
        pass
    removed = page.evaluate("(sels) => { let n = 0; for (const s of sels) for (const el of "
                            "document.querySelectorAll(s)) { el.remove(); n++; } return n; }", CONSENT_CONTAINERS)
    if removed:
        actions.append(f"removed {removed} cookie banner(s)")

    # 2. Modals that are pop-ups, not event details: their close button, then Escape.
    for modal in page.query_selector_all(_MODAL)[:5]:
        try:
            if not modal.is_visible() or not _POPUP_WORDS.search(modal.inner_text()[:2000]):
                continue
            close = modal.query_selector("[aria-label*='close' i], [aria-label*='dismiss' i], .close, "
                                         "[data-dismiss='modal'], [data-bs-dismiss='modal']")
            if close is None:
                for button in modal.query_selector_all("button, [role=button], a")[:20]:
                    if CLOSE_TEXT.match(button.inner_text() or button.get_attribute("aria-label") or ""):
                        close = button
                        break
            if close is not None:
                _press(close)
                actions.append("closed a pop-up")
            else:
                page.keyboard.press("Escape")
                actions.append("pressed Escape on a pop-up")
        except Exception:
            continue

    # 3. Whatever still covers the page.
    try:
        covered = page.evaluate(_UNCOVER_JS)
    except Exception:
        covered = 0
    if covered:
        actions.append(f"removed {covered} overlay(s)")


def reveal(page, actions: list[str], max_more: int) -> None:
    """Infinite scroll, then "Load more" buttons, each at most max_more times."""
    try:
        height = page.evaluate("document.body.scrollHeight")
        scrolled = 0
        for _ in range(max_more):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            _quiet(page, 3000)
            new = page.evaluate("document.body.scrollHeight")
            if new <= height:
                break
            height, scrolled = new, scrolled + 1
        if scrolled:
            actions.append(f"scrolled {scrolled} time(s) to load more")
    except Exception:
        pass
    pressed = 0
    for _ in range(max_more):
        if not _click_text(page, "button, [role=button], a", MORE_TEXT, None, ""):
            break
        pressed += 1
        _quiet(page, 5000)
    if pressed:
        actions.append(f"pressed \"load more\" {pressed} time(s)")


def _click_first(page, selectors: list[str], actions: list[str] | None, note: str) -> bool:
    for selector in selectors:
        try:
            el = page.query_selector(selector)
            if el is not None and el.is_visible():
                _press(el)
                if actions is not None:
                    actions.append(note)
                _quiet(page, 2000)
                return True
        except Exception:
            continue
    return False


def _click_text(page, selector: str, pattern: re.Pattern, actions: list[str] | None, note: str,
                *, scope: str | None = None) -> bool:
    """Click the first visible element matching selector whose label matches pattern.

    scope: a selector the element must sit inside (a banner or dialog), so a "Decline"
    elsewhere on the page, say an RSVP form, is never pressed."""
    try:
        candidates = page.query_selector_all(selector)
    except Exception:
        return False
    for el in candidates[:400]:
        try:
            label = (el.inner_text() or el.get_attribute("aria-label") or "").strip()
            if len(label) > 60 or not pattern.match(label) or not el.is_visible():
                continue
            if scope and not el.evaluate("(e, s) => !!e.closest(s)", scope):
                continue
            # A link that leaves the page is navigation, not a pop-up button or "load more".
            href = el.get_attribute("href") or ""
            if el.evaluate("e => e.tagName") == "A" and href and not href.startswith(("#", "javascript:")):
                continue
            _press(el)
            if actions is not None:
                actions.append(note)
            return True
        except Exception:
            continue
    return False


def _press(el) -> None:
    """Click through the DOM: an overlay on top (often another pop-up) cannot block it,
    as it would block a simulated mouse click."""
    el.evaluate("e => e.click()")
