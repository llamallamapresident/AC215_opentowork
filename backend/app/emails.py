"""The daily email's HTML and plain text, and the small pages its links open.

Email HTML is its own medium: tables for layout, styles inline, no SVG, no scripts, and
every client a little different. So the digest is built here by hand, in the brand's
colors (assets/logo/README.md: crimson, ink, cream), light by default with a dark version
for the clients that honour prefers-color-scheme (Apple Mail, iOS, Outlook for Mac);
Gmail draws the light one, or its own inversion of it. 600px wide, one column, and the
picks' thumbnails shrink on a phone. Pictures are the event's own photo when it has an
https one, else its category's poster (app/email_assets/, made by
dev/make_email_art.py from the app's own art). The posters and the wordmark travel inside
the email as inline images (`cid:` references, attached by app/mailer.py), not as links to
the backend: Gmail fetches linked pictures from its own servers, which cannot reach a
laptop, and a tunnel's address changes, which would break the pictures of every email
already sent.

Layout: the first pick as a large card, the rest as compact rows, each with I'll go,
Interested and Not for me; then "You're going" for the week; then the footer with the
unsubscribe link. Every text from an event or the model is escaped here.

The pages (render_page): the confirm step behind each button (a mail scanner opens every
link in an email, so a link only shows a page and the decision needs its button pressed),
what happened after, the unsubscribe step, and a bad or expired link.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import notify

esc = html.escape

# The brand (assets/logo/README.md) and the app's category colors (frontend/src/styles.css:
# the light theme's --cat-<slug> for text, its tint behind it).
CRIMSON, CRIMSON_DARK = "#A51C30", "#C9344A"
INK, CREAM = "#1E1B18", "#F5F1E8"
MUTED, LINE, CARD = "#6B645C", "#E6DFD1", "#FFFFFF"
CATEGORY_COLORS = {
    "career": ("#1d4b8f", "#e6edf7"), "academic": ("#14613f", "#e3f2ea"), "social": ("#a1173a", "#f9e5ea"),
    "arts": ("#5f3194", "#efe8f7"), "wellness": ("#0f6363", "#e0f2f2"), "community": ("#87420a", "#f8ece0"),
    "other": ("#4d535d", "#ecedef"),
}
CATEGORY_DARK = {"career": "#a9c8ff", "academic": "#8fe0b8", "social": "#ffa3b6", "arts": "#d4b8ff",
                 "wellness": "#94e3e3", "community": "#ffc89a", "other": "#b4bac2"}
CATEGORY_LABELS = {"career": "Career", "academic": "Academic", "social": "Social", "arts": "Arts & culture",
                   "wellness": "Wellness", "community": "Community", "other": "Other"}
FONT = "'DM Sans','Avenir Next',-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
NUMBERS = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five"}


@dataclass
class Rendered:
    subject: str
    preheader: str
    html: str
    text: str
    images: dict[str, bytes] = field(default_factory=dict)  # inline pictures by file name


ASSETS = Path(__file__).resolve().parent / "email_assets"
INLINE_DOMAIN = "yardbird"
INLINE_RE = re.compile(r"cid:([a-z0-9.-]+)@" + INLINE_DOMAIN)


def art_url(name: str) -> str:
    """A picture served by the backend, for the pages the links open (a browser loads it)."""
    return f"{notify.PUBLIC_API_URL}/email/art/{quote(name)}"


def inline(name: str) -> str:
    """An email_assets picture sent inside the email; render_digest attaches each one used."""
    return f"cid:{name}@{INLINE_DOMAIN}"


def inline_images(markup: str) -> dict[str, bytes]:
    """The email_assets pictures `markup` refers to, by file name, each once."""
    return {name: (ASSETS / name).read_bytes() for name in dict.fromkeys(INLINE_RE.findall(markup))}


def _category(card: dict) -> str:
    return card.get("category") if card.get("category") in CATEGORY_COLORS else "other"


def photo_url(card: dict) -> str | None:
    """The event's photo when it is served over https (an http one is blocked or warned
    about by most clients)."""
    image = (card.get("image_url") or "").strip()
    return image if image.startswith("https://") and len(image) < 2000 else None


def picture_url(card: dict, square: bool = False) -> str:
    """The event's photo, else its category's poster (wide, or the square thumbnail)."""
    return photo_url(card) or inline(f"poster-{_category(card)}{'-square' if square else ''}.jpg")


def _start(card: dict) -> datetime:
    return datetime.fromisoformat(card["start_time"])


def _end(card: dict) -> datetime | None:
    return datetime.fromisoformat(card["end_time"]) if card.get("end_time") else None


def when_line(card: dict, now: datetime) -> str:
    return notify.when_text(_start(card), _end(card), now)


def place_line(card: dict) -> str:
    return notify.place_text({"location_name": card.get("location_name"),
                              "location_address": card.get("location_address"),
                              "tags_json": [{"slug": s} for s in card.get("general_tags") or []]})


def meta_line(card: dict, now: datetime) -> str:
    place = place_line(card)
    return f"{when_line(card, now)} · {place}" if place else when_line(card, now)


def _cut(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit * 0.6 else cut).rstrip(" ,;:-") + "…"


def friends_line(card: dict) -> str:
    """'@maya is going', '@maya and @sam are going', '@maya and 2 friends are going'."""
    names = [f"@{n}" for n in card.get("friends_going") or [] if isinstance(n, str)]
    if not names:
        return ""
    if len(names) == 1:
        return f"{names[0]} is going"
    if len(names) == 2:
        return f"{names[0]} and {names[1]} are going"
    return f"{names[0]} and {len(names) - 1} friends are going"


# -- subject, preheader, intro -------------------------------------------------------------

def subject_line(digest) -> str:
    weekday = notify.WEEKDAYS_LONG[notify.local_day(digest.now).weekday()]
    if digest.picks:
        first = _cut(digest.picks[0]["event"]["title"], 60)
        rest = len(digest.picks) - 1
        return f"{weekday}: {first}" + (f" + {rest} more {'pick' if rest == 1 else 'picks'}" if rest else "")
    first = _cut(digest.plans[0]["title"], 60)
    rest = len(digest.plans) + digest.more_plans - 1
    return f"{weekday}: you're going to {first}" + (f" + {rest} more" if rest else "")


def _plans_count(digest) -> int:
    return len(digest.plans) + digest.more_plans


def preheader(digest) -> str:
    parts = []
    if digest.picks:
        n = len(digest.picks)
        parts.append(f"{NUMBERS.get(n, str(n))} {'pick' if n == 1 else 'picks'} for you today")
    plans = _plans_count(digest)
    if plans:
        parts.append(f"you're going to {plans} {'event' if plans == 1 else 'events'} this week")
    text = " · ".join(parts)
    return text[:1].upper() + text[1:]


def intro(digest) -> str:
    if not digest.picks:
        return "No new picks today, but here's what you're going to."
    if digest.personalized:
        return "Picked for you from what you've hearted, saved and told us you like."
    return "A few of the best things on campus this week. Heart the ones you like and these get more personal."


# -- HTML ---------------------------------------------------------------------------------

STYLE = f"""
  body {{ margin:0; padding:0; background:{CREAM}; -webkit-text-size-adjust:100%; }}
  table {{ border-collapse:collapse; }}
  img {{ border:0; line-height:100%; outline:none; text-decoration:none; }}
  a {{ color:{CRIMSON}; }}
  .yb-btn:hover {{ opacity:.88; }}
  @media (max-width:620px) {{
    .yb-wrap {{ width:100% !important; }}
    .yb-pad {{ padding-left:16px !important; padding-right:16px !important; }}
    .yb-thumb {{ width:76px !important; height:76px !important; }}
    .yb-thumb-cell {{ width:88px !important; }}
    .yb-hero-title {{ font-size:21px !important; }}
    .yb-date {{ font-size:10px !important; letter-spacing:.04em !important; }}
    .yb-hello {{ font-size:24px !important; }}
  }}
  .yb-dark {{ display:none; mso-hide:all; }}
  @media (prefers-color-scheme: dark) {{
    body, .yb-bg {{ background:#141210 !important; }}
    .yb-card {{ background:#1F1C19 !important; border-color:#34302B !important; }}
    .yb-text {{ color:{CREAM} !important; }}
    .yb-muted {{ color:#B8AFA3 !important; }}
    .yb-line {{ border-color:#34302B !important; }}
    .yb-why {{ background:#2A2420 !important; color:#EDE6DA !important; }}
    .yb-ghost {{ background:#1F1C19 !important; border-color:#4A443D !important; color:{CREAM} !important; }}
    .yb-tile {{ background:#2A2420 !important; }}
    .yb-light {{ display:none !important; }}
    .yb-dark {{ display:block !important; }}
    a.yb-link, .yb-accent {{ color:#F07A8C !important; }}
{{dark_categories}}
  }}
"""


STYLE = STYLE.replace("{dark_categories}", "\n".join(
    f"    .yb-cat-{slug} {{ color:{color} !important; }}" for slug, color in CATEGORY_DARK.items()))


def _button(label: str, href: str, kind: str = "solid", small: bool = False) -> str:
    """A button: a padded inline-block link, so a row of them wraps on a narrow phone
    instead of pushing the email wider than the screen."""
    pad = "8px 13px" if small else "11px 18px"
    size = "13px" if small else "14px"
    if kind == "solid":
        look = f"background:{CRIMSON};color:#FFFFFF;border:1px solid {CRIMSON};"
        cls = "yb-btn"
    else:
        look = f"background:#FFFFFF;color:{INK};border:1px solid {LINE};"
        cls = "yb-btn yb-ghost"
    return (f'<a href="{esc(href)}" class="{cls}" style="display:inline-block;margin:0 6px 8px 0;{look}'
            f'border-radius:999px;padding:{pad};font-family:{FONT};font-size:{size};font-weight:700;line-height:1;'
            f'text-decoration:none;white-space:nowrap;">{esc(label)}</a>')


def _actions(user_id: int, card: dict, now: datetime, small: bool) -> str:
    event_id = card["id"]
    return ('<div style="font-size:0;line-height:0;">'
            + _button("I'll go", notify.action_url(user_id, "going", event_id, now=now), "solid", small)
            + _button("♥ Interested", notify.action_url(user_id, "like", event_id, now=now), "ghost", small)
            + _button("Not for me", notify.action_url(user_id, "dislike", event_id, now=now), "ghost", small)
            + "</div>")


def _pill(card: dict) -> str:
    category = _category(card)
    color, tint = CATEGORY_COLORS[category]
    return (f'<span style="display:inline-block;background:{tint};color:{color};border-radius:999px;'
            f'padding:4px 10px;font-family:{FONT};font-size:12px;font-weight:700;letter-spacing:.02em;">'
            f'{esc(CATEGORY_LABELS[category])}</span>')


def _why(text: str) -> str:
    if not text:
        return ""
    return (f'<div class="yb-why" style="margin:12px 0 14px;background:#FBF3EE;border-radius:12px;padding:10px 12px;'
            f'font-family:{FONT};font-size:14px;line-height:1.45;color:#4A3F36;">'
            f'<span style="color:{CRIMSON};font-weight:700;">✦</span>&nbsp;{esc(_cut(text, 200))}</div>')


def _small_line(text: str, extra: str = "", cls: str = "yb-muted") -> str:
    return (f'<div class="{cls}" style="font-family:{FONT};font-size:14px;line-height:1.45;color:{MUTED};{extra}">'
            f'{esc(text)}</div>') if text else ""


def _hero(user_id: int, pick: dict, now: datetime) -> str:
    card = pick["event"]
    link = notify.event_url(card["id"])
    friends = friends_line(card)
    return f"""
<tr><td class="yb-pad" style="padding:0 24px 16px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" class="yb-card"
         style="background:{CARD};border:1px solid {LINE};border-radius:18px;border-collapse:separate;overflow:hidden;">
    <tr><td style="padding:0;line-height:0;font-size:0;">
      <a href="{esc(link)}"><img src="{esc(picture_url(card))}" width="552" alt=""
         style="display:block;width:100%;max-width:552px;height:auto;border-radius:18px 18px 0 0;background:{CATEGORY_COLORS[_category(card)][0]};"></a>
    </td></tr>
    <tr><td style="padding:18px 20px 12px;">
      {_pill(card)}
      <div style="height:10px;line-height:10px;font-size:10px;">&nbsp;</div>
      <a href="{esc(link)}" class="yb-text yb-hero-title" style="font-family:{FONT};font-size:23px;line-height:1.25;font-weight:700;color:{INK};text-decoration:none;">{esc(_cut(card["title"], 140))}</a>
      <div style="height:6px;line-height:6px;font-size:6px;">&nbsp;</div>
      {_small_line(meta_line(card, now))}
      {_small_line(friends, f"color:{CRIMSON};font-weight:600;margin-top:4px;", "yb-accent")}
      {_why(pick.get("why", ""))}
      {_actions(user_id, card, now, small=False)}
    </td></tr>
  </table>
</td></tr>"""


def _thumb(card: dict, color: str) -> str:
    """A photo is cropped to the square as a CSS background (clients without background
    images show the category color); a poster is its own square, an <img>, because no
    client draws an inline (cid:) picture as a CSS background."""
    photo = photo_url(card)
    if photo:
        return (f'<div class="yb-thumb" style="width:104px;height:104px;border-radius:12px;background-color:{color};'
                f"background-image:url('{esc(photo)}');background-size:cover;background-position:center;\">&nbsp;</div>")
    return (f'<img class="yb-thumb" src="{esc(picture_url(card, square=True))}" width="104" height="104" alt=""'
            f' style="display:block;width:104px;height:104px;border-radius:12px;background:{color};">')


def _compact(user_id: int, pick: dict, now: datetime) -> str:
    card = pick["event"]
    link = notify.event_url(card["id"])
    color = CATEGORY_COLORS[_category(card)][0]
    friends = friends_line(card)
    why = pick.get("why", "")
    return f"""
<tr><td class="yb-pad" style="padding:0 24px 12px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" class="yb-card"
         style="background:{CARD};border:1px solid {LINE};border-radius:16px;border-collapse:separate;">
    <tr>
      <td class="yb-thumb-cell" width="120" valign="top" style="width:120px;padding:14px 0 14px 14px;">
        <a href="{esc(link)}" style="text-decoration:none;">{_thumb(card, color)}</a>
      </td>
      <td valign="top" style="padding:14px 16px 8px 14px;">
        <div class="yb-cat-{_category(card)}" style="font-family:{FONT};font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{color};">{esc(CATEGORY_LABELS[_category(card)])}</div>
        <a href="{esc(link)}" class="yb-text" style="display:block;margin-top:3px;font-family:{FONT};font-size:17px;line-height:1.3;font-weight:700;color:{INK};text-decoration:none;">{esc(_cut(card["title"], 110))}</a>
        {_small_line(meta_line(card, now), "margin-top:3px;font-size:13px;")}
        {_small_line(friends, f"color:{CRIMSON};font-weight:600;margin-top:2px;font-size:13px;", "yb-accent")}
        {_small_line(("✦ " + _cut(why, 160)) if why else "", "margin-top:6px;color:#4A3F36;font-size:14px;")}
        <div style="height:10px;line-height:10px;font-size:10px;">&nbsp;</div>
        {_actions(user_id, card, now, small=True)}
      </td>
    </tr>
  </table>
</td></tr>"""


def _section(title: str, note: str = "") -> str:
    note_html = (f'<span class="yb-muted" style="font-weight:500;color:{MUTED};letter-spacing:0;text-transform:none;">'
                 f'&nbsp;·&nbsp;{esc(note)}</span>') if note else ""
    return (f'<tr><td style="padding:20px 24px 10px;font-family:{FONT};font-size:12px;font-weight:800;'
            f'letter-spacing:.14em;text-transform:uppercase;color:{CRIMSON};" class="yb-pad yb-accent">{esc(title)}{note_html}</td></tr>')


def _plan_row(card: dict, now: datetime, last: bool) -> str:
    start = _start(card).astimezone(notify.LOCAL_TZ)
    color, tint = CATEGORY_COLORS[_category(card)]
    border = "" if last else f"border-bottom:1px solid {LINE};"
    link = notify.event_url(card["id"])
    return f"""
<tr><td class="yb-line" style="padding:12px 0;{border}">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
    <td width="58" valign="top" style="width:58px;">
      <div class="yb-tile" style="width:48px;border-radius:10px;background:{tint};text-align:center;padding:6px 0;font-family:{FONT};">
        <div style="font-size:10px;font-weight:800;letter-spacing:.1em;color:{color};">{notify.WEEKDAYS[start.weekday()].upper()}</div>
        <div class="yb-text" style="font-size:20px;font-weight:800;line-height:1.1;color:{INK};">{start.day}</div>
      </div>
    </td>
    <td valign="middle">
      <a href="{esc(link)}" class="yb-text" style="font-family:{FONT};font-size:16px;line-height:1.3;font-weight:700;color:{INK};text-decoration:none;">{esc(_cut(card["title"], 110))}</a>
      {_small_line(meta_line(card, now), "margin-top:2px;font-size:13px;")}
    </td>
    <td width="24" valign="middle" align="right" style="width:24px;font-family:{FONT};font-size:18px;color:{MUTED};">
      <a href="{esc(link)}" class="yb-muted" style="color:{MUTED};text-decoration:none;">›</a>
    </td>
  </tr></table>
</td></tr>"""


def _plans(digest) -> str:
    rows = "".join(_plan_row(card, digest.now, i == len(digest.plans) - 1) for i, card in enumerate(digest.plans))
    more = ""
    if digest.more_plans:
        more = (f'<div style="padding:4px 0 2px;font-family:{FONT};font-size:14px;font-weight:600;">'
                f'<a href="{esc(notify.APP_URL)}/saved?show=going" class="yb-link" style="color:{CRIMSON};text-decoration:none;">'
                f'+ {digest.more_plans} more in Saved ›</a></div>')
    return f"""
{_section("You're going", "this week")}
<tr><td class="yb-pad" style="padding:0 24px 8px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" class="yb-card"
         style="background:{CARD};border:1px solid {LINE};border-radius:16px;border-collapse:separate;">
    <tr><td style="padding:4px 18px 8px;">
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows}</table>
      {more}
    </td></tr>
  </table>
</td></tr>"""


def digest_html(digest, subject: str, pre: str) -> str:
    day = notify.local_day(digest.now)
    picks_html = ""
    if digest.picks:
        n = len(digest.picks)
        picks_html = _section("Today's picks" if n > 1 else "Today's pick",
                              "popular this week" if not digest.personalized else "")
        picks_html += _hero(digest.user_id, digest.picks[0], digest.now)
        picks_html += "".join(_compact(digest.user_id, pick, digest.now) for pick in digest.picks[1:])
    plans_html = _plans(digest) if digest.plans else ""
    unsubscribe = notify.unsubscribe_url(digest.user_id, now=digest.now)
    # Padding after the preheader so a client's preview does not run on into the body.
    filler = "&#847;&zwnj;&nbsp;" * 60
    return f"""<!doctype html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{esc(subject)}</title>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&amp;display=swap" rel="stylesheet">
<style>{STYLE}</style>
</head>
<body class="yb-bg" style="margin:0;padding:0;background:{CREAM};">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;font-size:1px;line-height:1px;color:{CREAM};">{esc(pre)}{filler}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" class="yb-bg" style="background:{CREAM};">
<tr><td align="center" style="padding:24px 0 32px;">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" class="yb-wrap" style="width:600px;max-width:600px;">
  <tr><td class="yb-pad" style="padding:0 24px 18px;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td valign="middle">
        <a href="{esc(notify.APP_URL)}" style="text-decoration:none;">
          <img class="yb-light" src="{esc(inline('yardbird-wordmark.png'))}" width="132" height="34" alt="Yardbird" style="display:block;width:132px;height:34px;">
          <!--[if !mso]><!--><img class="yb-dark" src="{esc(inline('yardbird-wordmark-dark.png'))}" width="132" height="34" alt="Yardbird" style="width:132px;height:34px;"><!--<![endif]-->
        </a>
      </td>
      <td valign="middle" align="right" class="yb-muted yb-date" style="font-family:{FONT};font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{MUTED};">{esc(notify.long_day(day))}</td>
    </tr></table>
  </td></tr>
  <tr><td class="yb-pad" style="padding:4px 24px 2px;">
    <div class="yb-text yb-hello" style="font-family:{FONT};font-size:28px;line-height:1.2;font-weight:800;color:{INK};">Good morning, @{esc(digest.username)}</div>
    <div class="yb-muted" style="margin-top:8px;font-family:{FONT};font-size:15px;line-height:1.5;color:{MUTED};">{esc(intro(digest))}</div>
  </td></tr>
  {picks_html}
  {plans_html}
  <tr><td align="center" class="yb-pad" style="padding:22px 24px 6px;">
    {_button("Open Yardbird", notify.APP_URL + "/", "solid")}
  </td></tr>
  <tr><td class="yb-pad" style="padding:18px 24px 0;">
    <div class="yb-line" style="border-top:1px solid {LINE};padding-top:18px;font-family:{FONT};font-size:12px;line-height:1.6;color:{MUTED};" >
      <span class="yb-muted" style="color:{MUTED};">You're getting this because you turned on the daily email in your Yardbird profile.
      Buttons above save your answer to Yardbird after one more tap.</span><br>
      <a href="{esc(unsubscribe)}" class="yb-link" style="color:{CRIMSON};font-weight:600;">Unsubscribe</a>
      <span class="yb-muted" style="color:{MUTED};">&nbsp;·&nbsp;</span>
      <a href="{esc(notify.APP_URL)}/profile#notifications" class="yb-link" style="color:{CRIMSON};font-weight:600;">Email settings</a>
    </div>
  </td></tr>
</table>
</td></tr>
</table>
</body>
</html>"""


# -- plain text ---------------------------------------------------------------------------

def digest_text(digest) -> str:
    lines = [f"Good morning, @{digest.username}", "", intro(digest), ""]
    if digest.picks:
        lines += ["TODAY'S PICKS", ""]
        for i, pick in enumerate(digest.picks, start=1):
            card = pick["event"]
            lines.append(f"{i}. {card['title']}")
            lines.append(f"   {meta_line(card, digest.now)}")
            if friends_line(card):
                lines.append(f"   {friends_line(card)}")
            if pick.get("why"):
                lines.append(f"   {_cut(pick['why'], 200)}")
            lines.append(f"   Details: {notify.event_url(card['id'])}")
            lines.append(f"   I'll go: {notify.action_url(digest.user_id, 'going', card['id'], now=digest.now)}")
            lines.append("")
    if digest.plans:
        lines += ["YOU'RE GOING THIS WEEK", ""]
        for card in digest.plans:
            lines.append(f"- {card['title']} ({meta_line(card, digest.now)})")
            lines.append(f"  {notify.event_url(card['id'])}")
        if digest.more_plans:
            lines.append(f"+ {digest.more_plans} more in Saved: {notify.APP_URL}/saved?show=going")
        lines.append("")
    lines += [f"Open Yardbird: {notify.APP_URL}/", "",
              "You're getting this because you turned on the daily email in your Yardbird profile.",
              f"Unsubscribe: {notify.unsubscribe_url(digest.user_id, now=digest.now)}"]
    return "\n".join(lines) + "\n"


def render_digest(digest) -> Rendered:
    subject = subject_line(digest)
    pre = preheader(digest)
    markup = digest_html(digest, subject, pre)
    return Rendered(subject=subject, preheader=pre, html=markup, text=digest_text(digest), images=inline_images(markup))


# -- the pages the links open --------------------------------------------------------------

ACTION_WORDS = {
    # action: (the question, the button, the result)
    "going": ("Going to this?", "Yes, I'll go", "You're going. It's in your Saved list."),
    "like": ("Save this as Interested?", "♥ Save as Interested", "Saved as Interested. Find it in your Saved list."),
    "dislike": ("Not for you?", "Not for me", "Got it. You'll see fewer events like this."),
}


def render_page(*, title: str, body: str, status_mark: str = "") -> str:
    """A small branded page: the logo, a card with `body` (already HTML), light and dark."""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="robots" content="noindex">
<title>{esc(title)} · Yardbird</title>
<style>
  :root {{ --bg:{CREAM}; --card:#fff; --text:{INK}; --muted:{MUTED}; --line:{LINE}; --accent:{CRIMSON}; }}
  @media (prefers-color-scheme: dark) {{ :root {{ --bg:#141210; --card:#1F1C19; --text:{CREAM}; --muted:#B8AFA3; --line:#34302B; --accent:{CRIMSON_DARK}; }} }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; min-height:100vh; background:var(--bg); color:var(--text); font-family:{FONT};
         display:flex; align-items:flex-start; justify-content:center; padding:48px 16px; }}
  main {{ width:100%; max-width:440px; }}
  .logo {{ display:block; width:132px; height:34px; margin:0 auto 22px; }}
  .logo-dark {{ display:none; }}
  @media (prefers-color-scheme: dark) {{ .logo-light {{ display:none; }} .logo-dark {{ display:block; }} }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:18px; padding:26px 24px; text-align:center; }}
  .mark {{ font-size:34px; line-height:1; margin-bottom:10px; color:var(--accent); }}
  h1 {{ font-size:22px; line-height:1.3; margin:0 0 6px; }}
  .event {{ font-weight:700; font-size:17px; margin:14px 0 4px; }}
  .meta, p {{ color:var(--muted); font-size:15px; line-height:1.5; margin:6px 0; }}
  form {{ margin:20px 0 6px; }}
  button, .btn {{ display:inline-block; border:1px solid var(--accent); background:var(--accent); color:#fff;
                  border-radius:999px; padding:12px 22px; font:700 15px/1 {FONT}; cursor:pointer; text-decoration:none; }}
  .btn-ghost {{ background:transparent; color:var(--text); border-color:var(--line); }}
  .links {{ margin-top:16px; display:flex; gap:10px; justify-content:center; flex-wrap:wrap; }}
</style></head>
<body><main>
  <a href="{esc(notify.APP_URL)}/" aria-label="Yardbird">
    <img class="logo logo-light" src="{esc(art_url('yardbird-wordmark.png'))}" alt="Yardbird">
    <img class="logo logo-dark" src="{esc(art_url('yardbird-wordmark-dark.png'))}" alt="">
  </a>
  <div class="card">{f'<div class="mark" aria-hidden="true">{status_mark}</div>' if status_mark else ''}{body}</div>
</main></body></html>"""


def _event_block(row: dict, now: datetime) -> str:
    place = notify.place_text(row)
    when = notify.when_text(row["start_time"], row.get("end_time"), now)
    meta = f"{when} · {place}" if place else when
    return f'<div class="event">{esc(row["title"])}</div><div class="meta">{esc(meta)}</div>'


def action_confirm_page(action: str, row: dict, now: datetime) -> str:
    question, button, _ = ACTION_WORDS[action]
    body = (f"<h1>{esc(question)}</h1>{_event_block(row, now)}"
            f'<form method="post"><button type="submit">{esc(button)}</button></form>'
            f'<div class="links"><a class="btn btn-ghost" href="{esc(notify.event_url(row["id"]))}">Open in Yardbird</a></div>')
    return render_page(title=question, body=body)


def action_done_page(action: str, row: dict, now: datetime) -> str:
    _, _, result = ACTION_WORDS[action]
    body = (f"<h1>{esc(result)}</h1>{_event_block(row, now)}"
            f'<div class="links"><a class="btn" href="{esc(notify.APP_URL)}/saved">See Saved</a>'
            f'<a class="btn btn-ghost" href="{esc(notify.event_url(row["id"]))}">Open the event</a></div>')
    return render_page(title=result, body=body, status_mark="✓")


def problem_page(title: str, message: str) -> str:
    body = (f"<h1>{esc(title)}</h1><p>{esc(message)}</p>"
            f'<div class="links"><a class="btn" href="{esc(notify.APP_URL)}/">Open Yardbird</a></div>')
    return render_page(title=title, body=body)


def unsubscribe_confirm_page(email: str) -> str:
    body = (f"<h1>Stop the daily email?</h1><p>No more morning picks to {esc(email)}. "
            f"You can turn it back on in your profile at any time.</p>"
            f'<form method="post"><button type="submit">Unsubscribe</button></form>'
            f'<div class="links"><a class="btn btn-ghost" href="{esc(notify.APP_URL)}/profile#notifications">Email settings</a></div>')
    return render_page(title="Unsubscribe", body=body)


def unsubscribe_done_page() -> str:
    body = ("<h1>You're unsubscribed</h1><p>You won't get the daily email any more. "
            "Turn it back on in your profile whenever you like.</p>"
            f'<div class="links"><a class="btn" href="{esc(notify.APP_URL)}/profile#notifications">Email settings</a></div>')
    return render_page(title="Unsubscribed", body=body, status_mark="✓")
