"""What the reviewer's accepts and rejects taught us, and nothing more.

A rejected candidate leaves the buffer and is never seen again, so scoring the
candidate itself teaches nothing. What carries the score is what candidates have
in common -- the region they are in, the kind of organisation, the language --
so that the next round can prefer what was kept and avoid what was not. This is
the recommender's own idea (recommender/DESIGN.md: score the tags, not the
events) applied to sources instead of events.

A term's score is (accepts - rejects) / (accepts + rejects + PRIOR), so one
decision moves a term a little and ten move it a lot: a single reject never
turns a whole region off. Scores sit in [-1, 1].
"""
from __future__ import annotations

# How many decisions a term needs before its score is worth most of its range.
# Two: one accept leaves a term at +0.33, three at +0.6, ten at +0.83.
PRIOR = 2.0

# What the model reports about a candidate, and what is therefore scored.
# Kept short on purpose: every extra term splits the evidence further, and a
# round only ever yields a hundred decisions.
FACETS = ("region", "kind", "language")


def terms(candidate: dict) -> list[str]:
    """The scored terms of one candidate, as "facet:value" strings."""
    out = []
    for facet in FACETS:
        value = (candidate.get(facet) or "").strip().lower()
        if value:
            out.append(f"{facet}:{value}")
    return out


def score(counts: dict, term: str) -> float:
    """This term's taste, in [-1, 1]. An unknown term scores 0, not -1."""
    seen = counts.get(term) or {}
    accepts = float(seen.get("accepts", 0))
    rejects = float(seen.get("rejects", 0))
    if not accepts and not rejects:
        return 0.0
    return (accepts - rejects) / (accepts + rejects + PRIOR)


def record(counts: dict, candidate: dict, accepted: bool) -> dict:
    """Fold one decision into the counts. Returns the same dict, changed."""
    for term in terms(candidate):
        seen = counts.setdefault(term, {"accepts": 0, "rejects": 0})
        seen["accepts" if accepted else "rejects"] += 1
    return counts


def evidence(counts: dict, term: str) -> int:
    seen = counts.get(term) or {}
    return int(seen.get("accepts", 0)) + int(seen.get("rejects", 0))


def preferences(counts: dict, limit: int = 6) -> tuple[list[str], list[str]]:
    """(prefer, avoid): the terms worth telling the next round about.

    Only terms with real evidence and a real lean are named. A term the
    reviewer has judged once is not yet a preference; 0.25 is about two
    one-sided decisions.
    """
    liked, disliked = [], []
    for term in counts:
        if evidence(counts, term) < 2:
            continue
        value = score(counts, term)
        if value >= 0.25:
            liked.append((value, term))
        elif value <= -0.25:
            disliked.append((value, term))
    liked.sort(reverse=True)
    disliked.sort()
    return ([t for _, t in liked[:limit]], [t for _, t in disliked[:limit]])


def phrase(terms_: list[str]) -> str:
    """"region:massachusetts" -> "massachusetts (region)", for a prompt."""
    out = []
    for term in terms_:
        facet, _, value = term.partition(":")
        out.append(f"{value} ({facet})")
    return ", ".join(out)
