"""The candidate buffer: what is waiting for a person, and what they taught us.

One JSON file (state.json) holds the buffer, the counts behind the scores, and
the hosts already decided. A round tops the buffer back up to BUFFER_SIZE, so
accepting ten candidates means the next round looks for ten -- and looks for
them where the reviewer has been saying yes.

Part of each round is asked for with no preferences at all (EXPLORE_SHARE). A
loop that only ever asks for more of what was kept converges on one region and
stops being able to discover anything, which is the opposite of the point.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx

import browse
import config
import tastes
import verify

EMPTY = {"version": 1, "rounds": 0, "counts": {}, "buffer": [], "decided": {}}


def load(path: Path | None = None) -> dict:
    path = Path(path or config.STATE_FILE)
    if not path.exists():
        return json.loads(json.dumps(EMPTY))
    state = json.loads(path.read_text(encoding="utf-8"))
    for key, value in EMPTY.items():
        state.setdefault(key, json.loads(json.dumps(value)))
    return state


def save(state: dict, path: Path | None = None) -> None:
    path = Path(path or config.STATE_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def candidate_id(url: str) -> str:
    """Stable and short, so a candidate can be named on the command line."""
    return hashlib.sha256(url.strip().lower().encode()).hexdigest()[:10]


def _hosts_from_targets() -> set[str]:
    out = set()
    try:
        for target in json.loads(config.TARGETS_FILE.read_text(encoding="utf-8")):
            out.add(verify.host(target.get("url", "")))
    except (OSError, json.JSONDecodeError, TypeError):
        pass
    return out


def _hosts_from_crawler() -> set[str]:
    out = set()
    try:
        seeds = json.loads(config.SEEDS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return out
    for seed in seeds.get("seeds") or []:
        out.add(verify.host(seed.get("url", "")))
    for entry in seeds.get("ignore") or []:
        out.add((entry.get("host") or "").lower())
    return out


def _hosts_from_extractor() -> set[str]:
    out = set()
    pending = config.PENDING_DIR
    if pending.is_dir():
        for path in pending.glob("*.json"):
            try:
                proposal = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            out.add(verify.host((proposal.get("target") or {}).get("url", "")))
    try:
        rejected = json.loads(config.REJECTED_FILE.read_text(encoding="utf-8"))
        entries = rejected if isinstance(rejected, list) else rejected.get("rejected", [])
        for entry in entries:
            url = entry.get("url", "") if isinstance(entry, dict) else ""
            out.add(verify.host(url))
    except (OSError, json.JSONDecodeError, AttributeError, TypeError):
        pass
    return out


def known_hosts(state: dict) -> list[str]:
    """Every host the search should not bother returning.

    What we already read, what is already proposed, what was refused, and what
    is in the buffer waiting. Passed to the search as exclude_domains, so the
    round is spent on what we do not have.
    """
    hosts = set()
    hosts |= _hosts_from_targets()
    hosts |= _hosts_from_crawler()
    hosts |= _hosts_from_extractor()
    hosts |= {verify.host(c.get("url", "")) for c in state.get("buffer", [])}
    hosts |= {h for h in state.get("decided", {})}
    return sorted(h for h in hosts if h)


def fill(state: dict, brief: str, *, client: httpx.Client | None = None,
         fetcher: httpx.Client | None = None, now=None) -> dict:
    """Run one round: ask, verify, and add what is new. Returns a report."""
    wanted = max(0, config.BUFFER_SIZE - len(state["buffer"]))
    report = {"brief": brief, "wanted": wanted, "asked": 0, "proposed": 0,
              "added": 0, "unreachable": 0, "already_known": 0, "dropped": []}
    if not wanted:
        return report

    prefer, avoid = tastes.preferences(state["counts"])
    explore = round(wanted * config.EXPLORE_SHARE)
    plan = [("explore", explore), ("prefer", wanted - explore)]

    seen = {verify.host(c["url"]) for c in state["buffer"]} | set(state.get("decided", {}))
    excluded = known_hosts(state)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    state["rounds"] = int(state.get("rounds", 0)) + 1

    for mode, count in plan:
        remaining = count
        while remaining > 0:
            batch = min(config.BATCH_SIZE, remaining)
            remaining -= batch
            report["asked"] += batch
            found = browse.ask(
                brief,
                count=batch,
                # An exploring batch names no preferences, so that a region or
                # kind nothing is known about can still come back -- but it
                # still carries what the reviewer refused. Exploration aims at
                # our ignorance, not at a no we have already been given.
                prefer=prefer if mode == "prefer" else [],
                avoid=avoid,
                exclude_domains=excluded,
                client=client,
            )
            report["proposed"] += len(found)

            fresh = []
            for candidate in found:
                url = (candidate.get("url") or "").strip()
                site = verify.host(url)
                if not site or site in seen:
                    report["already_known"] += 1
                    continue
                seen.add(site)
                fresh.append(candidate)

            kept, dropped = ([], []) if not config.VERIFY else verify.verify_all(fresh, client=fetcher)
            if not config.VERIFY:
                kept = fresh
            report["unreachable"] += len(dropped)
            report["dropped"] += [{"url": d.get("url"), "why": d["dropped_because"]} for d in dropped]

            for candidate in kept:
                state["buffer"].append({
                    **candidate,
                    "id": candidate_id(candidate["url"]),
                    "found_at": stamp,
                    "round": state["rounds"],
                    "found_by": mode,
                })
                report["added"] += 1

    return report


def decide(state: dict, candidate_id_: str, accepted: bool, reason: str = "",
           now=None) -> dict:
    """Accept or reject one candidate: it leaves the buffer and teaches the counts."""
    found = next((c for c in state["buffer"] if c["id"] == candidate_id_), None)
    if found is None:
        raise KeyError(candidate_id_)
    state["buffer"] = [c for c in state["buffer"] if c["id"] != candidate_id_]
    tastes.record(state["counts"], found, accepted)
    state.setdefault("decided", {})[verify.host(found["url"])] = {
        "url": found["url"],
        "name": found.get("name"),
        "accepted": accepted,
        "reason": reason,
        "at": (now or datetime.now(timezone.utc)).isoformat(),
        "terms": tastes.terms(found),
    }
    return found
