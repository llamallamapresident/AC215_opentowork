"""Renders the daily email's pictures into backend/app/email_assets/ (committed).

Email clients draw no SVG and no CSS gradients worth the name, so an event without a photo
gets a PNG poster instead of the app's live one (frontend/src/styles.css .art, art.js
CATEGORY_ICONS): the same colors, pattern and icon, one per category, 1120x560 (twice the
email's 560px width, for sharp screens) as a JPEG, and a 208px square from its middle for
the compact rows' thumbnails. JPEG because the posters travel inside every email
(app/mailer.py, inline images): 40-85 KB each against 330-430 KB as PNG. Also the
wordmarks, scaled down from assets/logo.

    cd backend && uv run python dev/make_email_art.py

Needs Google Chrome (headless screenshots) and macOS's sips (JPEG and the crop). Rerun after changing the art's look; the
output is deterministic enough that an unchanged look gives the same pictures.
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "backend" / "app" / "email_assets"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WIDTH, HEIGHT = 1120, 560

# frontend/src/styles.css: each category's -solid token and its glow's neighbour hue.
COLORS = {
    "career": ("#2f5f9e", "#2f8fc4"), "academic": ("#1f7350", "#2c9a86"), "social": ("#b02a4f", "#e0644f"),
    "arts": ("#6f43a6", "#b257c0"), "wellness": ("#1b6f73", "#34a37a"), "community": ("#9a4f12", "#d7922c"),
    "other": ("#575d68", "#6b7c99"),
}


def css_rules() -> str:
    """The .art rules from styles.css, verbatim, so the posters cannot drift from the app."""
    css = (ROOT / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
    keep = [m.group(0) for m in re.finditer(r"^\.art(?:-[a-z]+)?\s*\{[^}]*\}", css, re.M)
            if not m.group(0).startswith((".art-photo", ".art-backdrop", ".art-square", ".art-banner"))]
    return "\n".join(keep)


def icons() -> dict[str, list[str]]:
    """art.js CATEGORY_ICONS, read out of the source."""
    source = (ROOT / "frontend" / "src" / "art.js").read_text(encoding="utf-8")
    block = source[source.index("export const CATEGORY_ICONS = {"):]
    block = block[:block.index("\n}\n") + 2]
    out = {}
    for name, body in re.findall(r"^  (\w+): \[(.*?)\],", block, re.M | re.S):
        out[name] = re.findall(r"'([^']+)'", body)
    return out


def page(category: str, paths: list[str]) -> str:
    solid, glow = COLORS[category]
    svg = "".join(f'<path d="{d}"/>' for d in paths)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
:root {{ --cat-{category}-solid: {solid}; }}
html, body {{ margin: 0; width: {WIDTH}px; height: {HEIGHT}px; overflow: hidden; background: {solid}; }}
{css_rules()}
.art {{ display: block; width: {WIDTH}px; height: {HEIGHT}px; --art-gx: 22%; --art-gy: 10%; --art-angle: -8deg; --art-shift: 6px 10px; }}
.art-texture {{ background-size: 44px 44px; }}
.art-texture, .art-face, .art-emblem {{ display: block; }}
.art-emblem {{ display: grid; width: 360px; height: 360px; }}
.art-icon {{ width: 200px; height: 200px; }}
</style></head><body>
<span class="art art-{category}"><span class="art-texture"></span>
<span class="art-face"><span class="art-emblem"><svg class="art-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
 stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{svg}</svg></span></span></span>
</body></html>"""


def shoot(html: str, target: Path, width: int, height: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "page.html"
        src.write_text(html, encoding="utf-8")
        subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                        f"--window-size={width},{height}", f"--screenshot={target}", src.as_uri()],
                       check=True, capture_output=True, timeout=60)


def sips(*args: str) -> None:
    subprocess.run(["sips", *args], check=True, capture_output=True, timeout=60)


def main() -> int:
    if not Path(CHROME).exists():
        print("Google Chrome is needed for the screenshots", file=sys.stderr)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    found = icons()
    for category in COLORS:
        with tempfile.TemporaryDirectory() as tmp:
            png, square = Path(tmp) / "poster.png", Path(tmp) / "square.png"
            shoot(page(category, found[category]), png, WIDTH, HEIGHT)
            wide, small = OUT / f"poster-{category}.jpg", OUT / f"poster-{category}-square.jpg"
            sips("-s", "format", "jpeg", "-s", "formatOptions", "80", str(png), "--out", str(wide))
            sips("-c", str(HEIGHT), str(HEIGHT), str(png), "--out", str(square))
            sips("-Z", "208", "-s", "format", "jpeg", "-s", "formatOptions", "85", str(square), "--out", str(small))
        print("wrote", wide.relative_to(ROOT), "and", small.name)
    # The wordmarks, at twice the header's 132x34, drawn on the email's own background
    # (cream, and the dark version's near-black): assets/logo's PNGs have a white ground,
    # which shows as a box on cream.
    for name, svg, ground in (("yardbird-wordmark.png", "yardbird-wordmark.svg", "#F5F1E8"),
                              ("yardbird-wordmark-dark.png", "yardbird-wordmark-dark.svg", "#141210")):
        logo = (ROOT / "assets" / "logo" / svg).as_uri()
        html = (f'<!doctype html><html><body style="margin:0;background:{ground}">'
                f'<img src="{logo}" style="width:264px;height:68px;display:block;object-fit:contain"></body></html>')
        shoot(html, OUT / name, 264, 68)
        print("wrote", (OUT / name).relative_to(ROOT))
    (OUT / "README.md").write_text(
        "Pictures for the daily email (app/emails.py), sent inside each email as inline images\n"
        "(app/mailer.py); the wordmarks are also served at /email/art/<name> for the pages its links open.\n"
        "Made by `backend/dev/make_email_art.py` from frontend/src/styles.css and assets/logo; rerun it\n"
        "rather than editing these by hand.\n", encoding="utf-8")
    print(json.dumps(sorted(p.name for p in OUT.glob("*.*") if p.suffix in (".png", ".jpg"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
