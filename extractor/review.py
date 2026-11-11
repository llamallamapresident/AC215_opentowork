"""Review proposals in pending/: list them, accept one into targets.json, or reject it.

--discover, --discover-from and --heal write proposals to PENDING_DIR and never
touch targets.json (discover.py). This is the person's side of that gate:

    python main.py --pending                       what is waiting, one line each
    python main.py --accept harvard_gsas           into targets.json + SOURCES.md
    python main.py --reject harvard_foo --reason "past events only"

--accept validates the target against contracts/target.schema.json, then:
    add   appends it to targets.json (refused if the source_id is already there)
    fix   replaces the entry with the same source_id (refused if there is none)
It writes the row for it in SOURCES.md's Active table (replacing the old row for
a fix, and removing the source from the Candidates table if it was listed there)
and deletes the proposal. It does not commit: the person reviews the diff
(`git diff`) and commits the three files together, as before.

--reject deletes the proposal and records why in REJECTED_FILE
(extractor/rejected.json, committed), which --discover-from and the crawler read
so a rejected site is not proposed again. Remove its entry there to allow it.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import config
from targets import validate_items

log = logging.getLogger("extractor")

ACTIVE_HEADER = "## Active"
CANDIDATES_HEADER = "## Candidates"

# How each parse method reads a site, for the SOURCES.md row.
_PLATFORM = {
    "localist": "Localist",
    "trumba": "Trumba",
    "tribe": "WordPress + The Events Calendar",
    "ics": "iCalendar feed",
    "jsonld": "schema.org Event markup",
    "llm": "no structured data",
    "auto": "detected per run",
}


class ReviewError(Exception):
    """A proposal that cannot be accepted or rejected as asked."""


def _write(path: Path, text: str) -> None:
    """Committed files keep \\n line endings, also when written on Windows."""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def host(url: str) -> str:
    """As the crawler's classify.host, so rejected hosts compare equal there."""
    return urlsplit(url or "").hostname or ""


# -- listing --------------------------------------------------------------------------

def load(pending_dir: Path | None = None) -> list[tuple[Path, dict]]:
    """Every proposal in pending/, oldest first."""
    directory = Path(pending_dir or config.PENDING_DIR)
    out = []
    for path in sorted(directory.glob("*.json")):
        try:
            out.append((path, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("%s cannot be read: %s", path.name, exc)
    out.sort(key=lambda item: item[1].get("generated_at", ""))
    return out


def summary_line(proposal: dict) -> str:
    t = proposal["target"]
    tried = proposal.get("trial") or {}
    counts = (f"{tried.get('accepted', 0)} accepted / {tried.get('rejected', 0)} rejected in trial"
              if tried else "no trial")
    flags = f"  ⚠ {len(proposal.get('warnings') or [])} warning(s)" if proposal.get("warnings") else ""
    return f"{proposal['action']:3}  {t['source_id']:28} {t['parse']:8} {counts:38} {t['url']}{flags}"


def listing(pending_dir: Path | None = None) -> str:
    proposals = load(pending_dir)
    if not proposals:
        return f"nothing pending in {Path(pending_dir or config.PENDING_DIR)}"
    lines = [f"{len(proposals)} proposal(s) in {Path(pending_dir or config.PENDING_DIR)}:", ""]
    lines += [summary_line(p) for _, p in proposals]
    lines += ["", "Open a file for its sample events and evidence, then --accept <source_id> or "
                  "--reject <source_id> --reason \"...\"."]
    return "\n".join(lines)


# -- accepting ------------------------------------------------------------------------

def accept(source_id: str, *, pending_dir: Path | None = None, targets_path: Path | None = None,
           sources_md: Path | None = None) -> str:
    """Move a proposal into targets.json and SOURCES.md; delete it. Returns a summary."""
    path, proposal = _find(source_id, pending_dir)
    target = proposal["target"]
    errors = validate_items([target])
    if errors:
        raise ReviewError("the proposed target does not match target.schema.json:\n  " + "\n  ".join(errors))

    targets_path = Path(targets_path or config.TARGETS_FILE)
    targets = json.loads(targets_path.read_text(encoding="utf-8"))
    same = [i for i, t in enumerate(targets) if t.get("source_id") == target["source_id"]]
    if proposal["action"] == "add":
        if same:
            raise ReviewError(f"{target['source_id']} is already in {targets_path.name}; a change to it "
                              "needs a fix proposal (--heal)")
        clash = [t["source_id"] for t in targets if host(t.get("url", "")) == host(target["url"])
                 and t.get("url") == target["url"]]
        if clash:
            raise ReviewError(f"{target['url']} is already read as {clash[0]}")
        targets.append(target)
    else:
        if len(same) != 1:
            raise ReviewError(f"a fix needs exactly one {target['source_id']} in {targets_path.name}; "
                              f"found {len(same)}")
        targets[same[0]] = target
    _write(targets_path, json.dumps(targets, indent=2, ensure_ascii=False) + "\n")

    sources_md = Path(sources_md or Path(__file__).resolve().parent / "SOURCES.md")
    row_note = _write_sources_row(sources_md, proposal)
    path.unlink()
    verb = "added to" if proposal["action"] == "add" else "replaced in"
    return "\n".join([
        f"{target['source_id']}: {verb} {targets_path}",
        f"  SOURCES.md: {row_note}",
        f"  deleted {path}",
        "Next: check `git diff`, run `python contracts/validate_fixtures.py`, and commit targets.json, "
        "SOURCES.md and the deleted proposal together.",
    ])


def sources_row(proposal: dict) -> str:
    t = proposal["target"]
    tried = proposal.get("trial") or {}
    endpoint = "the listing page" if t["parse"] in ("llm", "jsonld", "auto") else f"`{t['url']}`"
    volume = f"{tried['accepted']} in trial" if tried.get("accepted") is not None else "?"
    via = " (rendered in a browser)" if t.get("fetch") == "playwright" else ""
    name = (t.get("name") or t["source_id"]).replace("|", "/")
    site = proposal.get("crawled_url") or t["url"]
    platform = _PLATFORM.get(t["parse"], t["parse"]) + via
    return (f"| `{t['source_id']}` | [{name}]({site}) | {platform} | `{t['parse']}` | {endpoint} | "
            f"{t.get('category') or 'from classification'} | {volume} |")


def _write_sources_row(sources_md: Path, proposal: dict) -> str:
    if not sources_md.exists():
        return "not found; add the row by hand"
    text = sources_md.read_text(encoding="utf-8")
    sid = proposal["target"]["source_id"]
    row = sources_row(proposal)
    lines = text.split("\n")
    pattern = re.compile(rf"^\|\s*`{re.escape(sid)}`\s*\|")

    # Out of the Candidates table, if it was listed there.
    candidates_at = _section(lines, CANDIDATES_HEADER)
    removed_candidate = False
    if candidates_at is not None:
        for i in range(candidates_at, _section_end(lines, candidates_at)):
            if pattern.match(lines[i]):
                del lines[i]
                removed_candidate = True
                break

    active_at = _section(lines, ACTIVE_HEADER)
    if active_at is None:
        return "no Active table found; add the row by hand:\n    " + row
    end = _section_end(lines, active_at)
    for i in range(active_at, end):
        if pattern.match(lines[i]):
            lines[i] = row
            note = "row replaced"
            break
    else:
        last = max(i for i in range(active_at, end) if lines[i].startswith("|"))
        lines.insert(last + 1, row)
        note = "row added"
    if removed_candidate:
        note += ", removed from Candidates"
    _write(sources_md, "\n".join(lines))
    return note


def _section(lines: list[str], header: str) -> int | None:
    for i, line in enumerate(lines):
        if line.strip() == header:
            return i
    return None


def _section_end(lines: list[str], start: int) -> int:
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            return i
    return len(lines)


# -- rejecting ------------------------------------------------------------------------

def reject(source_id: str, reason: str, *, pending_dir: Path | None = None,
           rejected_file: Path | None = None, now: datetime | None = None) -> str:
    if not reason or not reason.strip():
        raise ReviewError("say why with --reason, so the next person does not propose it again")
    path, proposal = _find(source_id, pending_dir)
    rejected_file = Path(rejected_file or config.REJECTED_FILE)
    entries = load_rejected(rejected_file)
    target = proposal["target"]
    entries = [e for e in entries if e.get("source_id") != target["source_id"]]
    entries.append({
        "source_id": target["source_id"],
        "url": target["url"],
        "crawled_url": proposal.get("crawled_url"),
        "hosts": sorted({h for h in (host(target["url"]), host(proposal.get("crawled_url") or "")) if h}),
        "reason": reason.strip(),
        "rejected_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
    })
    _write(rejected_file, json.dumps(entries, indent=2, ensure_ascii=False) + "\n")
    path.unlink()
    return (f"{target['source_id']}: rejected ({reason.strip()}); recorded in {rejected_file}, "
            f"deleted {path}. Commit both.")


def load_rejected(rejected_file: Path | None = None) -> list[dict]:
    try:
        data = json.loads(Path(rejected_file or config.REJECTED_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def rejected_hosts(rejected_file: Path | None = None) -> set[str]:
    return {h for e in load_rejected(rejected_file) for h in e.get("hosts") or []}


def _find(source_id: str, pending_dir: Path | None) -> tuple[Path, dict]:
    directory = Path(pending_dir or config.PENDING_DIR)
    path = directory / f"{source_id}.json"
    if not path.exists():
        waiting = ", ".join(p.stem for p in directory.glob("*.json")) or "none"
        raise ReviewError(f"no proposal {path.name} in {directory} (pending: {waiting})")
    try:
        return path, json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ReviewError(f"{path.name} is not valid JSON: {exc}") from exc
