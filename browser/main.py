"""The browser: find event-listing sites anywhere on the web, for a person to judge.

    python main.py --brief "Boston, MA"      fill the buffer for a place or a theme
    python main.py --pending                 what is waiting, one line each
    python main.py --accept <id>             keep it; the counts learn from it
    python main.py --reject <id> --reason "past events only"
    python main.py --tastes                  what the accepts and rejects have taught
    python main.py --export-seeds <file>     accepted sites, as crawler seeds

The crawler walks sites it is given (crawler/seeds.json) and cannot leave them.
The browser is how that list grows: one grounded model call searches the web,
every answer is fetched before it is believed, and a person accepts or rejects
each one. Those decisions score what the candidates have in common -- region,
kind, language -- and the next round asks for more of what was kept.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import browse
import buffer
import config
import tastes


def pending(state: dict) -> str:
    if not state["buffer"]:
        return "Nothing is waiting. Run --brief \"<a place or a theme>\" to look for sites."
    lines = [f"{len(state['buffer'])} waiting (round {state.get('rounds', 0)}):", ""]
    for candidate in state["buffer"]:
        lines.append(f"  {candidate['id']}  {candidate.get('name', '?')}")
        lines.append(f"              {candidate['url']}")
        facets = " / ".join(filter(None, (candidate.get("region"), candidate.get("kind"),
                                          candidate.get("language"))))
        mark = "explore" if candidate.get("found_by") == "explore" else ""
        lines.append(f"              {facets}{'  [' + mark + ']' if mark else ''}")
        lines.append(f"              {candidate.get('why', '')}")
        lines.append("")
    lines.append("--accept <id>, or --reject <id> --reason \"...\".")
    return "\n".join(lines)


def show_tastes(state: dict) -> str:
    counts = state["counts"]
    if not counts:
        return "Nothing judged yet, so every kind of site is equally worth looking at."
    rows = sorted(counts, key=lambda t: -tastes.score(counts, t))
    lines = ["term                              score   kept  refused", ""]
    for term in rows:
        seen = counts[term]
        lines.append(f"  {term:<30} {tastes.score(counts, term):+.2f}  "
                     f"{seen['accepts']:>5}  {seen['rejects']:>7}")
    prefer, avoid = tastes.preferences(counts)
    lines += ["", f"  next round favours: {tastes.phrase(prefer) or '(nothing yet)'}",
              f"  next round avoids:  {tastes.phrase(avoid) or '(nothing yet)'}"]
    return "\n".join(lines)


def export_seeds(state: dict, path: Path) -> str:
    """Accepted sites, in the shape crawler/seeds.json uses."""
    accepted = [d for d in state.get("decided", {}).values() if d["accepted"]]
    if not accepted:
        return "Nothing has been accepted yet, so there is nothing to export."
    import verify
    hosts = sorted({verify.host(d["url"]) for d in accepted})
    seeds = {
        "_comment": f"Written by browser/main.py --export-seeds from {len(accepted)} accepted "
                    "sites. Review before pointing the crawler at it.",
        "allowed_domains": hosts,
        "seeds": [{"url": d["url"], "note": d.get("name") or ""} for d in accepted],
        "ignore": [],
    }
    path.write_text(json.dumps(seeds, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return (f"{len(accepted)} accepted site(s) over {len(hosts)} host(s) written to {path}.\n"
            f"Next: read it, then `cd crawler && uv run python main.py --max-pages 50` "
            f"with SEEDS_FILE={path}.")


def report_line(report: dict) -> str:
    return "\n".join([
        f"Round for {report['brief']!r}: wanted {report['wanted']}, "
        f"asked for {report['asked']}, the model proposed {report['proposed']}.",
        f"  added {report['added']}  |  already known {report['already_known']}  "
        f"|  unreachable {report['unreachable']}",
    ] + [f"    dropped {d['url']}: {d['why']}" for d in report["dropped"][:10]])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--brief", help="a place or a theme to look for sites about")
    parser.add_argument("--pending", action="store_true", help="what is waiting for review")
    parser.add_argument("--accept", metavar="ID")
    parser.add_argument("--reject", metavar="ID")
    parser.add_argument("--reason", default="", help="why, for --reject")
    parser.add_argument("--tastes", action="store_true", help="what the decisions taught")
    parser.add_argument("--export-seeds", metavar="FILE")
    parser.add_argument("--state", metavar="FILE", help="use this state file")
    args = parser.parse_args(argv)

    path = Path(args.state) if args.state else config.STATE_FILE
    state = buffer.load(path)

    if args.pending:
        print(pending(state))
        return 0
    if args.tastes:
        print(show_tastes(state))
        return 0
    if args.export_seeds:
        print(export_seeds(state, Path(args.export_seeds)))
        return 0
    if args.accept or args.reject:
        which = args.accept or args.reject
        try:
            decided = buffer.decide(state, which, accepted=bool(args.accept), reason=args.reason)
        except KeyError:
            print(f"No candidate {which} is waiting. --pending lists them.", file=sys.stderr)
            return 1
        save_state(state, path)
        verb = "accepted" if args.accept else "rejected"
        print(f"{verb} {decided.get('name') or decided['url']}\n"
              f"  taught: {', '.join(tastes.terms(decided))}\n"
              f"  {len(state['buffer'])} still waiting; the next --brief round will "
              f"look for {config.BUFFER_SIZE - len(state['buffer'])} more.")
        return 0
    if args.brief:
        try:
            report = buffer.fill(state, args.brief)
        except browse.BrowseError as exc:
            # Whatever was added before the failure is kept: a round that dies
            # halfway should not throw away the candidates it already found.
            save_state(state, path)
            print(exc, file=sys.stderr)
            return 1
        save_state(state, path)
        print(report_line(report))
        return 0

    parser.print_help()
    return 0


def save_state(state: dict, path: Path) -> None:
    buffer.save(state, path)


if __name__ == "__main__":
    raise SystemExit(main())
