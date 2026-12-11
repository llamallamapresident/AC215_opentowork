"""Seeds 100 demo accounts with a believable start on Yardbird, so every part of the app
has something to show on the live site: the deck's reasons and match tiers, Catalog's Top
picks, Social's friends' plans and friend requests, Saved, the daily picks, Chat's "what
are my friends going to", the Recap (this month so far), and Pecking Order's crowd
(Popular on campus, people like you, the newcomer's mix). seed_recap_demo.py makes one
student for the Recap; this makes a whole campus.

The live site's rules (2026-12-11): only demo users and their activity (RSVPs, hearts,
friends, the deck's signals) on events already in the database, never a new event or a
copy of another database; fake emails at example.edu; and a way to delete it all after
the showcase (`remove`).

    cd backend
    # 1. The roster: 100 people, their usernames, emails and passwords (refuses to overwrite):
    uv run python dev/seed_demo_accounts.py make-accounts --out ../.cache/demo/accounts.csv
    # 2. Write it all. --dry-run does everything, prints what it made, then rolls it back.
    uv run python dev/seed_demo_accounts.py seed --accounts ../.cache/demo/accounts.csv [--dry-run]
    # 3. What the showcase accounts see, read the way the API reads it (no sign-in needed):
    uv run python dev/seed_demo_accounts.py check
    # 4. Undo: every demo account, everything that points at them, and any engagement
    #    model fit while they were there.
    uv run python dev/seed_demo_accounts.py remove

On the cluster it runs inside the live backend, which has the database's address. The
script comes in on stdin (`python -`); the CSV goes to one pod first, so pick the pod once:

    POD=$(kubectl -n yardbird get pod -l app=backend -o jsonpath='{.items[0].metadata.name}')
    kubectl -n yardbird exec -i $POD -c backend -- sh -c 'umask 077; cat > /tmp/demo_accounts.csv' < ../.cache/demo/accounts.csv
    kubectl -n yardbird exec -i $POD -c backend -- python - seed --accounts /tmp/demo_accounts.csv --dry-run < dev/seed_demo_accounts.py
    kubectl -n yardbird exec -i $POD -c backend -- python - seed --accounts /tmp/demo_accounts.csv < dev/seed_demo_accounts.py
    kubectl -n yardbird exec $POD -c backend -- rm /tmp/demo_accounts.csv
    kubectl -n yardbird exec -i deploy/backend -c backend -- python - check < dev/seed_demo_accounts.py
    # after the showcase (needs no file but this one):
    kubectl -n yardbird exec -i deploy/backend -c backend -- python - remove < dev/seed_demo_accounts.py

Who they are. Every email is at example.edu, a domain kept for examples, and the daily
email stays off for every account, so nothing is ever sent to one. Usernames and emails
come from the roster below and are the same on every run (only the passwords are random,
and only in the CSV), so `remove` and a rerun of `seed` find exactly these accounts, by
username and email together, without the CSV and without touching anyone else's.
  - Seven showcase accounts, each for one part of a demo (the `note` column of the CSV):
    priya_raman (the busy undergrad: this month's recap, lots of friends, plans with
    them, two friend requests waiting), jordan_okafor (a CS PhD student: seminars),
    sofia_marquez (an MBA: startups and mixers), ethanliu (a policy student), hana_k
    (joined yesterday, answered the quiz, no history yet: the cold start from stated
    picks), leo_brennan (brand new: signs in to the onboarding quiz), samwhit (browses a
    lot and never saves: a feed learned from looks alone).
  - 93 more in friend groups: six undergraduate houses and seven graduate programs, each
    with its own tastes (13 personas) and habits (enthusiast, regular, picky, mostly
    Catalog, skipped the quiz, brand new).

What it writes, dated as if it happened since Yardbird opened on December 1 (so the
Recap opens on this month: an account made after last month ended has nothing before it):
  - Each account and its profile picks, made the way the quiz and /profile make them.
  - Friendships, dense inside a group and sparse across, plus pending requests.
  - Their browsing, simulated session by session in time order across everyone: the deck
    showing the events in the database up to ten weeks ahead (leaning to what they like,
    to what friends are going to and to what is soon), each card's impression and dwell,
    then a heart, I'll go, Maybe, Not for me, a pass or nothing; sometimes the details or
    the event's link; some sessions in Catalog's list instead (logged looks, not
    evidence, as signals.is_evidence says). A Going brings a friend along now and then.
    Going on an event that has started is "went" for the Recap; never on one that started
    before they joined (the Recap counts an event in the month it started), which gets a
    Maybe instead.
  - Then the ranking, as the API and the nightly pass would leave it: each account's totals
    (ranking.rebuild), then ranking.offline (the engagement refit and its gate, everyone's
    totals, the crowd's tastes, tag similarity, neighbours).

Picks are deterministic for the same roster and events (seeded by SEED and each username);
the passwords are the CSV's, never printed.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import secrets
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

# backend/ on the path for `app`: this file's parent folder when it sits in backend/dev/,
# else the working directory (on the cluster it comes in on stdin, with /app/backend as
# the working directory, and has no __file__).
_here = globals().get("__file__")
for _root in ([Path(_here).resolve().parents[1]] if _here else []) + [Path.cwd()]:
    if (_root / "app" / "__init__.py").exists():
        sys.path.insert(0, str(_root))
        break

from jsonschema import Draft202012Validator  # noqa: E402
from psycopg import sql  # noqa: E402
from pwdlib import PasswordHash  # noqa: E402

from app import db, ranking, recap, taxonomy  # noqa: E402
from app import persona as written_profile  # noqa: E402

SEED = 20261210
DEMO_DOMAIN = "example.edu"   # kept for examples: no student's address
USERNAME = re.compile(r"^[a-z0-9_]{3,20}$")   # main.USERNAME_PATTERN, the column's CHECK

LAUNCH = datetime(2026, 12, 1, 14, tzinfo=timezone.utc)   # 9 AM in New York: the first accounts
HISTORY_FROM = LAUNCH                # events over before this are in nobody's window
DECK_AHEAD = timedelta(days=75)      # the deck reaches into next term, the far end less often
CATALOG_AHEAD = timedelta(days=14)   # Catalog's default window ("2weeks")
FAR = timedelta(days=21)             # past this, a heart turns into I'll go half as often

hasher = PasswordHash.recommended()   # the same hasher as app/security.py


def _validator(name: str) -> Draft202012Validator:
    """A contract's validator, built the way app/main.py builds its own (without importing
    the whole app for it)."""
    schema = json.loads((taxonomy.CONTRACTS_DIR / name).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


# -- who they are ------------------------------------------------------------------------------

# Friend groups. The level decides the "I'm a..." pick and the email's domain.
COHORTS = {
    "adams": ("undergrad", "Adams House"), "eliot": ("undergrad", "Eliot House"),
    "lowell": ("undergrad", "Lowell House"), "quincy": ("undergrad", "Quincy House"),
    "winthrop": ("undergrad", "Winthrop House"), "canaday": ("undergrad", "Canaday (first-years)"),
    "seas": ("grad", "SEAS PhD"), "hks": ("grad", "Kennedy School"), "hbs": ("grad", "HBS MBA"),
    "gsas": ("grad", "GSAS humanities"), "health": ("grad", "Public health"), "gsd": ("grad", "Design school"),
    "climate": ("grad", "Climate fellows"), "staff": ("staff", "Postdocs and staff"),
}
AUDIENCE = {"undergrad": "undergrads", "grad": "grad-students", "staff": "faculty-staff"}
AUDIENCE_TAGS = frozenset({"undergrads", "grad-students", "faculty-staff", "alumni", "families-kids"})

# Habits. sessions: visits a week (the first weeks of a new app, so often); cards: deck
# cards a visit; like_bar: how good a card must look to get a heart (higher is pickier);
# go/maybe: what a heart becomes; dislike: how readily they press Not for me; catalog:
# share of visits spent in Catalog's list.
BEHAVIORS = {
    "enthusiast": dict(sessions=8.0, cards=(8, 15), like_bar=0.45, go=0.48, maybe=0.15, dislike=0.20, catalog=0.15),
    "regular": dict(sessions=4.5, cards=(6, 12), like_bar=0.85, go=0.38, maybe=0.15, dislike=0.32, catalog=0.2),
    "picky": dict(sessions=3.5, cards=(5, 10), like_bar=1.25, go=0.42, maybe=0.10, dislike=0.55, catalog=0.15),
    "catalog": dict(sessions=4.5, cards=(4, 8), like_bar=0.85, go=0.36, maybe=0.20, dislike=0.15, catalog=0.75),
    "skipper": dict(sessions=4.0, cards=(6, 12), like_bar=0.85, go=0.34, maybe=0.15, dislike=0.35, catalog=0.2),
    "lurker": dict(sessions=8.0, cards=(10, 20), like_bar=99.0, go=0.0, maybe=0.0, dislike=0.0, catalog=0.3),
    "newcomer": dict(sessions=0.0, cards=(0, 0), like_bar=0.85, go=0.4, maybe=0.15, dislike=0.2, catalog=0.0),
    "fresh": dict(sessions=0.0, cards=(0, 0), like_bar=0.85, go=0.4, maybe=0.15, dislike=0.2, catalog=0.0),
}

# Tastes. cats/subs/tags/sources: how much each pulls (negative pushes away); quiz: what they
# pick on the onboarding quiz (categories, an extra category some add, timing and format);
# refine: what some add on /profile later (kinds, sources, perks, and Less of).
PERSONAS = {
    "arts": dict(
        cats={"arts": 1.6, "social": 0.5, "academic": 0.1, "community": 0.0, "wellness": 0.1, "career": -0.7},
        subs={"exhibition": 0.8, "film-screening": 0.7, "music-concert": 0.7, "theater-dance": 0.6,
              "literary-reading": 0.4, "tour": 0.4, "arts-workshop": 0.5, "comedy-open-mic": 0.4},
        tags={"evening": 0.35, "weekend": 0.3, "free": 0.2, "virtual": -0.5},
        sources={"harvard_art_museums": 0.8, "harvard_radcliffe": 0.3},
        quiz=dict(categories=["arts"], extra=["social", "community"], tags=["evening", "weekend", "in-person"]),
        refine=dict(subcategories=["exhibition", "film-screening", "music-concert", "theater-dance", "literary-reading"],
                    sources=["harvard_art_museums", "harvard_radcliffe"], tags=["free"],
                    less_categories=["career"], less_subcategories=["info-session", "career-fair"])),
    "social": dict(
        cats={"social": 1.5, "arts": 0.5, "wellness": 0.3, "community": 0.2, "academic": -0.5, "career": -0.3},
        subs={"party-mixer": 0.8, "food-drink": 0.9, "games-trivia": 0.6, "festival-celebration": 0.7,
              "cultural-affinity": 0.5, "student-org": 0.4, "comedy-open-mic": 0.4},
        tags={"food-provided": 0.8, "free": 0.5, "evening": 0.5, "weekend": 0.3, "virtual": -0.7, "morning": -0.3},
        sources={},
        quiz=dict(categories=["social"], extra=["arts", "wellness"], tags=["evening", "weekend", "in-person"]),
        refine=dict(subcategories=["food-drink", "party-mixer", "games-trivia", "festival-celebration"],
                    sources=[], tags=["food-provided", "free"],
                    less_categories=[], less_subcategories=["seminar-colloquium", "lecture"])),
    "career_ug": dict(
        cats={"career": 1.5, "academic": 0.3, "social": 0.2, "community": 0.0, "arts": -0.2, "wellness": -0.1},
        subs={"career-fair": 0.6, "info-session": 0.6, "networking": 0.7, "interview-prep": 0.8, "career-skills": 0.6,
              "industry-talk": 0.6, "fellowships-funding": 0.5, "grad-school": 0.4},
        tags={"food-provided": 0.3, "afternoon": 0.2, "virtual": -0.1},
        sources={"harvard_ocs": 0.8, "harvard_ilab": 0.3},
        quiz=dict(categories=["career"], extra=["academic", "social"], tags=["afternoon", "in-person"]),
        refine=dict(subcategories=["interview-prep", "networking", "industry-talk", "career-fair"],
                    sources=["harvard_ocs"], tags=["food-provided"],
                    less_categories=[], less_subcategories=["exhibition"])),
    "wellness": dict(
        cats={"wellness": 1.6, "social": 0.7, "community": 0.3, "arts": 0.1, "academic": -0.3, "career": -0.2},
        subs={"fitness-class": 0.8, "outdoor-recreation": 0.8, "sports-game": 0.7, "mental-health": 0.6,
              "outing-trip": 0.6, "health-info": 0.3, "food-drink": 0.3},
        tags={"morning": 0.4, "weekend": 0.4, "free": 0.3, "virtual": -0.6},
        sources={"harvard_forest": 0.7},
        quiz=dict(categories=["wellness"], extra=["social", "community"], tags=["morning", "weekend", "in-person"]),
        refine=dict(subcategories=["outdoor-recreation", "fitness-class", "mental-health"],
                    sources=["harvard_forest"], tags=["free"],
                    less_categories=[], less_subcategories=["seminar-colloquium"])),
    "humanities": dict(
        cats={"academic": 1.0, "arts": 0.9, "community": 0.3, "social": 0.0, "career": -0.6, "wellness": -0.1},
        subs={"book-talk": 0.9, "literary-reading": 0.8, "reading-group": 0.7, "lecture": 0.5,
              "panel-discussion": 0.3, "exhibition": 0.4, "film-screening": 0.3},
        tags={"evening": 0.2, "afternoon": 0.2},
        sources={"harvard_library": 0.6, "harvard_radcliffe": 0.7},
        quiz=dict(categories=["academic", "arts"], extra=["community"], tags=["afternoon", "evening"]),
        refine=dict(subcategories=["book-talk", "literary-reading", "reading-group", "lecture"],
                    sources=["harvard_radcliffe", "harvard_library"], tags=[],
                    less_categories=["career"], less_subcategories=[])),
    "stem_ug": dict(
        cats={"academic": 0.9, "career": 0.8, "social": 0.3, "arts": 0.0, "community": -0.2, "wellness": 0.0},
        subs={"workshop-training": 0.7, "entrepreneurship": 0.7, "industry-talk": 0.6, "lecture": 0.4,
              "seminar-colloquium": 0.3, "games-trivia": 0.3, "info-session": 0.3},
        tags={"food-provided": 0.4, "evening": 0.2},
        sources={"harvard_seas": 0.7, "harvard_ilab": 0.6, "harvard_hdsi": 0.4},
        quiz=dict(categories=["academic", "career"], extra=["social"], tags=["evening", "in-person"]),
        refine=dict(subcategories=["workshop-training", "entrepreneurship", "industry-talk"],
                    sources=["harvard_seas", "harvard_ilab"], tags=["food-provided"],
                    less_categories=[], less_subcategories=["thesis-defense"])),
    "civic": dict(
        cats={"community": 1.3, "academic": 0.8, "social": 0.2, "career": 0.1, "arts": 0.0, "wellness": -0.1},
        subs={"politics-policy": 0.9, "activism-advocacy": 0.7, "volunteering-service": 0.6, "panel-discussion": 0.5,
              "lecture": 0.4, "diversity-inclusion": 0.4},
        tags={"evening": 0.2, "free": 0.2},
        sources={"harvard_hks": 0.6, "harvard_salata": 0.3},
        quiz=dict(categories=["community", "academic"], extra=["social"], tags=["evening"]),
        refine=dict(subcategories=["politics-policy", "activism-advocacy", "volunteering-service"],
                    sources=["harvard_hks"], tags=["free"], less_categories=[], less_subcategories=["career-fair"])),
    "cs_grad": dict(
        cats={"academic": 1.4, "career": 0.6, "social": 0.2, "arts": 0.0, "community": -0.1, "wellness": -0.1},
        subs={"seminar-colloquium": 0.8, "workshop-training": 0.7, "lecture": 0.6, "conference-symposium": 0.6,
              "industry-talk": 0.5, "entrepreneurship": 0.4, "thesis-defense": 0.3},
        tags={"afternoon": 0.2, "food-provided": 0.3},
        sources={"harvard_seas": 0.9, "harvard_hdsi": 0.8, "harvard_bkc": 0.6},
        quiz=dict(categories=["academic"], extra=["career"], tags=["afternoon", "in-person"]),
        refine=dict(subcategories=["seminar-colloquium", "workshop-training", "conference-symposium"],
                    sources=["harvard_seas", "harvard_hdsi", "harvard_bkc"], tags=["food-provided"],
                    less_categories=[], less_subcategories=["career-fair", "party-mixer"])),
    "policy": dict(
        cats={"community": 1.3, "academic": 1.0, "career": 0.3, "social": 0.1, "arts": -0.1, "wellness": -0.2},
        subs={"politics-policy": 1.0, "panel-discussion": 0.7, "activism-advocacy": 0.6, "lecture": 0.5,
              "governance-town-hall": 0.5, "book-talk": 0.3},
        tags={"evening": 0.1, "hybrid": 0.1},
        sources={"harvard_hks": 1.0, "harvard_salata": 0.5, "harvard_jchs": 0.3, "harvard_bkc": 0.3},
        quiz=dict(categories=["community", "academic"], extra=["career"], tags=["evening", "in-person"]),
        refine=dict(subcategories=["politics-policy", "panel-discussion", "lecture"],
                    sources=["harvard_hks", "harvard_salata"], tags=[],
                    less_categories=[], less_subcategories=["fitness-class"])),
    "mba": dict(
        cats={"career": 1.3, "social": 0.8, "academic": 0.2, "community": 0.0, "arts": 0.0, "wellness": 0.1},
        subs={"entrepreneurship": 1.0, "networking": 0.8, "industry-talk": 0.6, "party-mixer": 0.5,
              "food-drink": 0.4, "panel-discussion": 0.3},
        tags={"evening": 0.3, "food-provided": 0.3},
        sources={"harvard_hbs": 0.9, "harvard_ilab": 0.8},
        quiz=dict(categories=["career", "social"], extra=["arts"], tags=["evening", "in-person"]),
        refine=dict(subcategories=["entrepreneurship", "networking", "industry-talk"],
                    sources=["harvard_hbs", "harvard_ilab"], tags=["food-provided"],
                    less_categories=[], less_subcategories=["seminar-colloquium", "thesis-defense"])),
    "health": dict(
        cats={"academic": 1.0, "wellness": 0.9, "community": 0.6, "career": 0.2, "social": 0.1, "arts": 0.0},
        subs={"health-info": 0.8, "mental-health": 0.6, "lecture": 0.5, "seminar-colloquium": 0.5, "panel-discussion": 0.4},
        tags={"afternoon": 0.2},
        sources={"harvard_countway": 0.8, "harvard_library": 0.2},
        quiz=dict(categories=["academic", "wellness"], extra=["community"], tags=["afternoon"]),
        refine=dict(subcategories=["health-info", "mental-health", "lecture"], sources=["harvard_countway"], tags=[],
                    less_categories=[], less_subcategories=[])),
    "urban": dict(
        cats={"academic": 0.9, "community": 0.9, "arts": 0.5, "career": 0.2, "social": 0.1, "wellness": 0.0},
        subs={"lecture": 0.5, "panel-discussion": 0.5, "politics-policy": 0.5, "exhibition": 0.4, "tour": 0.4},
        tags={"evening": 0.1},
        sources={"harvard_jchs": 1.0, "harvard_hks": 0.3, "harvard_radcliffe": 0.2},
        quiz=dict(categories=["academic", "community", "arts"], extra=[], tags=["evening"]),
        refine=dict(subcategories=["panel-discussion", "politics-policy", "exhibition"], sources=["harvard_jchs"],
                    tags=[], less_categories=[], less_subcategories=[])),
    "climate": dict(
        cats={"academic": 1.0, "community": 0.8, "wellness": 0.3, "career": 0.2, "social": 0.1, "arts": 0.0},
        subs={"lecture": 0.5, "panel-discussion": 0.5, "activism-advocacy": 0.5, "outdoor-recreation": 0.4,
              "conference-symposium": 0.4},
        tags={"afternoon": 0.1},
        sources={"harvard_salata": 1.0, "harvard_forest": 0.7, "harvard_hks": 0.3},
        quiz=dict(categories=["academic", "community"], extra=["wellness"], tags=["afternoon"]),
        refine=dict(subcategories=["panel-discussion", "activism-advocacy", "conference-symposium"],
                    sources=["harvard_salata", "harvard_forest"], tags=[], less_categories=[], less_subcategories=[])),
    "staff": dict(
        cats={"academic": 1.1, "arts": 0.5, "community": 0.3, "social": -0.2, "career": -0.3, "wellness": 0.0},
        subs={"lecture": 0.6, "seminar-colloquium": 0.6, "book-talk": 0.5, "exhibition": 0.3},
        tags={"afternoon": 0.3, "morning": 0.2, "evening": -0.2},
        sources={"harvard_radcliffe": 0.5, "harvard_library": 0.4},
        quiz=dict(categories=["academic", "arts"], extra=[], tags=["afternoon", "morning"]),
        refine=dict(subcategories=["lecture", "book-talk", "seminar-colloquium"],
                    sources=["harvard_radcliffe", "harvard_library"], tags=[],
                    less_categories=["social"], less_subcategories=[])),
}

# The showcase accounts: fixed handles, join dates and notes, so a demo script can name them.
SHOWCASE = {
    "Priya Raman": dict(username="priya_raman", email="priya.raman", joined=datetime(2026, 12, 1, 21, tzinfo=timezone.utc),
                        note="Showcase: busy arts undergrad. This month's recap, ~15 friends, plans with them, "
                             "2 friend requests waiting. Start here."),
    "Jordan Okafor": dict(username="jordan_okafor", email="jokafor", joined=datetime(2026, 12, 2, 18, tzinfo=timezone.utc),
                          note="Showcase: CS PhD student. A seminar-heavy feed to contrast with Priya's."),
    "Sofia Marquez": dict(username="sofia_marquez", email="sofia.marquez", joined=datetime(2026, 12, 1, 23, tzinfo=timezone.utc),
                          note="Showcase: HBS MBA. Startups, networking and mixers; busy social life."),
    "Ethan Liu": dict(username="ethanliu", email="ethan.liu", joined=datetime(2026, 12, 3, 16, tzinfo=timezone.utc),
                      note="Showcase: Kennedy School policy student."),
    "Hana Kobayashi": dict(username="hana_k", email="hkobayashi", joined=datetime(2026, 12, 10, 17, tzinfo=timezone.utc),
                           note="Showcase: joined Dec 10, answered the quiz, no history yet (cold start from stated picks)."),
    "Leo Brennan": dict(username="leo_brennan", email="leo.brennan", joined=None,
                        note="Showcase: brand new, never onboarded. Signing in opens the quiz; a friend request waits."),
    "Sam Whitfield": dict(username="samwhit", email="sam.whitfield", joined=datetime(2026, 12, 2, 20, tzinfo=timezone.utc),
                          note="Showcase: browses a lot, never saves. Feed learned from looks alone."),
}

# (first, last, persona, cohort, behavior). Names are invented; showcases first.
ROSTER = [
    ("Priya", "Raman", "arts", "adams", "enthusiast"),
    ("Jordan", "Okafor", "cs_grad", "seas", "regular"),
    ("Sofia", "Marquez", "mba", "hbs", "enthusiast"),
    ("Ethan", "Liu", "policy", "hks", "regular"),
    ("Hana", "Kobayashi", "humanities", "winthrop", "newcomer"),
    ("Leo", "Brennan", "social", "canaday", "fresh"),
    ("Sam", "Whitfield", "stem_ug", "lowell", "lurker"),
    # Adams House: arts and humanities
    ("Clara", "Delacroix", "arts", "adams", "regular"), ("Mateo", "Alvarez", "arts", "adams", "regular"),
    ("Imani", "Brooks", "humanities", "adams", "regular"), ("Noah", "Pearlman", "humanities", "adams", "picky"),
    ("Aisha", "Bello", "arts", "adams", "enthusiast"), ("Tobias", "Lindqvist", "arts", "adams", "catalog"),
    ("Grace", "Whitaker", "humanities", "adams", "regular"), ("Yusuf", "Haddad", "social", "adams", "regular"),
    ("Lily", "Tran", "arts", "adams", "regular"), ("Ines", "Duarte", "arts", "adams", "newcomer"),
    # Eliot House: social and pre-professional
    ("Marcus", "Bennett", "career_ug", "eliot", "enthusiast"), ("Chloe", "Nakamura", "social", "eliot", "enthusiast"),
    ("Diego", "Santos", "social", "eliot", "regular"), ("Hannah", "Goldberg", "career_ug", "eliot", "regular"),
    ("Kwame", "Mensah", "career_ug", "eliot", "picky"), ("Isabella", "Romano", "social", "eliot", "regular"),
    ("Arjun", "Mehta", "career_ug", "eliot", "regular"), ("Zoe", "Fischer", "social", "eliot", "catalog"),
    ("Ryan", "Mahoney", "social", "eliot", "skipper"),
    # Lowell House: engineering and startups
    ("Kevin", "Park", "stem_ug", "lowell", "regular"), ("Ananya", "Iyer", "stem_ug", "lowell", "enthusiast"),
    ("Lucas", "Moreau", "stem_ug", "lowell", "regular"), ("Fatima", "Siddiqui", "stem_ug", "lowell", "regular"),
    ("Owen", "Gallagher", "career_ug", "lowell", "catalog"), ("Meilin", "Wu", "stem_ug", "lowell", "picky"),
    ("Ben", "Adler", "stem_ug", "lowell", "skipper"), ("Nadia", "Petrova", "stem_ug", "lowell", "regular"),
    ("Ezra", "Goldman", "stem_ug", "lowell", "fresh"),
    # Quincy House: outdoors, sports and friends
    ("Jake", "Morrison", "wellness", "quincy", "regular"), ("Amara", "Okonkwo", "wellness", "quincy", "enthusiast"),
    ("Tyler", "Reed", "wellness", "quincy", "regular"), ("Sienna", "Clarke", "social", "quincy", "regular"),
    ("Malik", "Johnson", "wellness", "quincy", "picky"), ("Ava", "Lindgren", "wellness", "quincy", "regular"),
    ("Carlos", "Ibarra", "social", "quincy", "regular"), ("Emma", "Sorensen", "wellness", "quincy", "catalog"),
    # Winthrop House: civic life and books
    ("Olivia", "Grant", "humanities", "winthrop", "regular"), ("Samir", "Qureshi", "civic", "winthrop", "regular"),
    ("Julia", "Weiss", "civic", "winthrop", "regular"), ("Nathan", "Cole", "civic", "winthrop", "picky"),
    ("Esther", "Abiola", "humanities", "winthrop", "regular"), ("Rohan", "Kapoor", "civic", "winthrop", "enthusiast"),
    ("Leah", "Feldstein", "civic", "winthrop", "regular"), ("Victor", "Huang", "humanities", "winthrop", "skipper"),
    # Canaday: first-years trying everything
    ("Ella", "Murphy", "social", "canaday", "enthusiast"), ("Kai", "Nakashima", "social", "canaday", "regular"),
    ("Sophie", "Laurent", "arts", "canaday", "regular"), ("Jamal", "Wright", "social", "canaday", "regular"),
    ("Ruby", "Chen", "arts", "canaday", "regular"), ("Felix", "Hartmann", "stem_ug", "canaday", "regular"),
    ("Nora", "Quinn", "social", "canaday", "picky"), ("Mia", "Kowalski", "social", "canaday", "fresh"),
    # SEAS: computer science and data
    ("Wei", "Sun", "cs_grad", "seas", "regular"), ("Elena", "Volkova", "cs_grad", "seas", "enthusiast"),
    ("Rahul", "Sharma", "cs_grad", "seas", "regular"), ("Hyunwoo", "Lee", "cs_grad", "seas", "picky"),
    ("Maria", "Gonzalez", "cs_grad", "seas", "regular"), ("Tomas", "Ruiz", "cs_grad", "seas", "catalog"),
    ("Sarah", "Kim", "cs_grad", "seas", "regular"), ("Ibrahim", "Diallo", "cs_grad", "seas", "regular"),
    ("Anika", "Johansson", "cs_grad", "seas", "skipper"),
    # Kennedy School: policy
    ("Gabriel", "Silva", "policy", "hks", "enthusiast"), ("Amina", "Yusuf", "policy", "hks", "regular"),
    ("Thomas", "Becker", "policy", "hks", "regular"), ("Laila", "Rahimi", "policy", "hks", "picky"),
    ("Patrick", "Dunne", "policy", "hks", "regular"), ("Mariana", "Costa", "policy", "hks", "catalog"),
    ("Kofi", "Asante", "policy", "hks", "regular"), ("Rebecca", "Stein", "policy", "hks", "regular"),
    # HBS: MBAs
    ("Alexander", "Hale", "mba", "hbs", "enthusiast"), ("Natalie", "Cho", "mba", "hbs", "regular"),
    ("Vikram", "Desai", "mba", "hbs", "regular"), ("Charlotte", "Dubois", "mba", "hbs", "regular"),
    ("Jonah", "Abrams", "mba", "hbs", "picky"), ("Camila", "Herrera", "mba", "hbs", "enthusiast"),
    ("Derek", "Hollis", "mba", "hbs", "regular"),
    # GSAS humanities, public health, design, climate, postdocs and staff
    ("Eleanor", "Whitman", "humanities", "gsas", "regular"), ("Javier", "Morales", "humanities", "gsas", "regular"),
    ("Ingrid", "Halvorsen", "humanities", "gsas", "picky"), ("Dmitri", "Sokolov", "humanities", "gsas", "regular"),
    ("Aaliyah", "Carter", "health", "health", "regular"), ("Minji", "Park", "health", "health", "regular"),
    ("Oluwaseun", "Adeyemi", "health", "health", "enthusiast"), ("Claire", "Beaumont", "health", "health", "picky"),
    ("Mohammed", "Alsayed", "urban", "gsd", "regular"), ("Freya", "Nilsson", "urban", "gsd", "regular"),
    ("Andre", "Baptiste", "urban", "gsd", "catalog"),
    ("Tessa", "Morgan", "climate", "climate", "regular"), ("Kenji", "Watanabe", "climate", "climate", "enthusiast"),
    ("Paloma", "Reyes", "climate", "climate", "regular"),
    ("Margaret", "Ellison", "staff", "staff", "regular"), ("Robert", "Ashford", "staff", "staff", "regular"),
    ("Anjali", "Rao", "staff", "staff", "picky"),
]

# For the passwords: three words and two digits, easy to read out and type in a demo.
WORDS = """acorn amber anchor apple arbor aspen atlas autumn badger basil beacon birch bison bloom
bramble breeze brook cabin canyon cedar cello chalk cider cinder clover cobalt comet copper coral
cotton crane crimson daisy delta dune ember falcon fern fig fjord flint forest garnet ginger glacier
granite harbor hazel heron hickory honey indigo iris ivory jasper juniper kestrel lagoon lantern
laurel lemon lilac linen lotus maple marble meadow mint moss nectar nutmeg oak oasis olive onyx
orchid otter paper pebble pepper pine plum poppy prairie quartz quill raven reed ridge river robin
saffron sage sequoia shale sierra silver slate sparrow spruce summit thistle thunder tide timber
topaz tulip velvet violet walnut willow wren zephyr""".split()


def _ascii(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower())


def _handle(first: str, last: str, rng: random.Random) -> str:
    """A username the way students pick them: maya_chen, mayachen, mchen, maya_c, mayachen27."""
    f, s = _ascii(first), _ascii(last)
    styles = [f"{f}_{s}", f"{f}{s}", f"{f[0]}{s}", f"{f}_{s[0]}", f"{f}{s}{rng.randint(2, 29):02d}", f"{s}_{f}"]
    return rng.choice(styles)[:20]


def _email_local(first: str, last: str, rng: random.Random) -> str:
    f, s = _ascii(first), _ascii(last)
    return rng.choice([f"{f}.{s}", f"{f}{s}", f"{f[0]}{s}", f"{f}_{s}", f"{f}.{s}{rng.randint(1, 9)}"])


def make_roster() -> list[dict]:
    """The 100 people, deterministic: names from ROSTER, handles and email styles from SEED."""
    out, handles, emails = [], set(), set()
    for first, last, persona, cohort, behavior in ROSTER:
        name = f"{first} {last}"
        rng = random.Random(f"{SEED}:{name}")
        show = SHOWCASE.get(name)
        handle = show["username"] if show else _handle(first, last, rng)
        while handle in handles or handle in main_reserved():
            handle = f"{handle[:17]}{rng.randint(10, 99)}"
        local = show["email"] if show else _email_local(first, last, rng)
        email = f"{local}@{DEMO_DOMAIN}"
        while email in emails:
            email = f"{local}{rng.randint(2, 9)}@{DEMO_DOMAIN}"
        handles.add(handle)
        emails.add(email)
        out.append(dict(username=handle, email=email, name=name, persona=persona, cohort=cohort,
                        behavior=behavior, note=show["note"] if show else ""))
    assert len(out) == 100, len(out)
    return out


def main_reserved() -> frozenset[str]:
    # main.RESERVED_USERNAMES, without importing the whole app for it.
    return frozenset({"admin", "administrator", "yardbird", "support", "help", "api", "root", "me", "you",
                      "staff", "moderator", "mod", "official", "system", "team", "plans"})


def make_accounts(path: Path, force: bool) -> int:
    if path.exists() and not force:
        sys.exit(f"{path} exists: its passwords may already be in use. Pass --force to replace it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = make_roster()
    for row in rows:
        row["password"] = "-".join(secrets.choice(WORDS) for _ in range(3)) + f"-{secrets.randbelow(90) + 10}"
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["username", "email", "password", "name", "persona", "cohort",
                                               "behavior", "note"])
        writer.writeheader()
        writer.writerows(rows)
    path.chmod(0o600)
    print(f"Wrote {len(rows)} accounts to {path} (readable by you only). Keep it out of git.")
    return 0


def read_accounts(path: Path) -> list[dict]:
    """The CSV's accounts, each checked against the roster: an address anywhere but
    example.edu, or a username and email this script would not make (so `remove` could
    not find it again), stops the run."""
    roster = {(r["username"], r["email"]) for r in make_roster()}
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        if row["email"].rsplit("@", 1)[-1] != DEMO_DOMAIN:
            sys.exit(f"{row['username']}: the email is not at {DEMO_DOMAIN}: refusing to seed it.")
        if (row["username"], row["email"]) not in roster:
            sys.exit(f"{row['username']}: not in this script's roster. Make the CSV with make-accounts.")
        if not USERNAME.fullmatch(row["username"]) or row["username"] in main_reserved():
            sys.exit(f"{row['username']!r} is not a valid username.")
        if row["persona"] not in PERSONAS or row["cohort"] not in COHORTS or row["behavior"] not in BEHAVIORS:
            sys.exit(f"{row['username']}: unknown persona, cohort or behavior.")
        if len(row["password"]) < 8:
            sys.exit(f"{row['username']}: the password must be at least 8 characters (main.Credentials).")
    return rows


# -- the events the simulation can use -----------------------------------------------------------

EVENTS_SQL = """
SELECT e.id, e.title, e.start_time, e.end_time, e.source_id, e.external_id, e.location_name,
       e.location_lat, e.location_lng, e.category, tg.tags_json
FROM events_effective e
LEFT JOIN LATERAL (
    SELECT json_agg(json_build_object('slug', t.tag_slug, 'kind', t.kind, 'auto_primary', t.auto_primary,
                                      'admin_primary', t.admin_primary) ORDER BY t.sort_order) AS tags_json
    FROM event_effective_tags t WHERE t.event_id = e.id
) tg ON true
WHERE NOT e.hidden AND e.duplicate_of IS NULL AND COALESCE(e.end_time, e.start_time) >= %(since)s
ORDER BY e.start_time, e.id
"""


@dataclass
class Event:
    id: int
    title: str
    start: datetime
    end: datetime | None
    source: str
    category: str
    subs: frozenset
    tags: frozenset          # general tags: format, access, perks, audience, timing
    timed: bool
    appeal: float            # how good it is for everyone (shared, so popular events emerge)
    ongoing: bool            # runs for days: shown while it runs, not only before it starts


def load_events(conn) -> list[Event]:
    rows = conn.execute(EVENTS_SQL, {"since": HISTORY_FROM}).fetchall()
    # One copy of each event listed twice (db.twins: a specific source over the Gazette, then
    # the lowest id), so nobody decides on both copies.
    hidden_twins: set[int] = set()
    for group in db.twin_groups(rows):
        keep = min(group, key=lambda r: (r["source_id"] in db.AGGREGATOR_SOURCES, r["id"]))
        hidden_twins |= {r["id"] for r in group if r["id"] != keep["id"]}
    out = []
    for row in rows:
        if row["id"] in hidden_twins or ranking.called_off(row):
            continue
        tags_json = row["tags_json"] or []
        general = frozenset(recap.general_tags(row))
        subs = frozenset(t["slug"] for t in tags_json if t.get("kind") == "subcategory")
        rng = random.Random(f"{SEED}:{row['source_id']}:{row['external_id']}")
        appeal = rng.gauss(0, 0.45) + (0.25 if "food-provided" in general else 0) + (0.1 if "free" in general else 0)
        end = row["end_time"]
        ongoing = "multi-day" in general or (end is not None and end - row["start_time"] > timedelta(hours=20))
        out.append(Event(id=row["id"], title=row["title"], start=row["start_time"], end=end,
                         source=row["source_id"], category=ranking.primary_category(row) or "other",
                         subs=subs, tags=general, timed=recap.is_timed(row), appeal=appeal, ongoing=ongoing))
    return out


# -- people --------------------------------------------------------------------------------------

def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


@dataclass
class Person:
    username: str
    email: str
    password: str
    name: str
    persona: str
    cohort: str
    behavior: str
    note: str
    rng: random.Random = None
    id: int = 0
    joined: datetime = None
    profile: dict | None = None      # None: never onboarded
    taste: dict = field(default_factory=dict)
    habits: dict = field(default_factory=dict)
    friends: set = field(default_factory=set)

    @property
    def level(self) -> str:
        return COHORTS[self.cohort][0]

    @property
    def active(self) -> bool:
        return self.behavior not in ("newcomer", "fresh")


def join_date(p: Person, now: datetime) -> datetime:
    show = SHOWCASE.get(p.name)
    if show is not None:
        return show["joined"] or now - timedelta(hours=2)
    if p.behavior == "fresh":
        return now - timedelta(hours=p.rng.uniform(1, 6))
    if p.behavior == "newcomer":
        return now - timedelta(days=p.rng.uniform(1, 2.5))
    # Half joined in the first days after Yardbird opened, the rest through word of mouth
    # in their group over the next week.
    r = p.rng.random()
    if r < 0.5:
        start, days = LAUNCH, 2.5
    elif r < 0.85:
        start, days = LAUNCH + timedelta(days=2.5), 4
    else:
        start, days = LAUNCH + timedelta(days=6.5), 2.5
    joined = start + timedelta(days=p.rng.uniform(0, days))
    return min(joined, now - timedelta(days=1))


def make_taste(p: Person, vocabulary: dict[str, list[str]]) -> dict:
    """The persona's tastes, made this person's own: each category nudged, and one or two
    side interests anywhere in the taxonomy."""
    base = PERSONAS[p.persona]
    cats = {c: w + p.rng.gauss(0, 0.3) for c, w in base["cats"].items()}
    subs = dict(base["subs"])
    for _ in range(p.rng.choice((1, 1, 2))):
        side = p.rng.choice(vocabulary["subcategory"])
        subs[side] = subs.get(side, 0) + p.rng.uniform(0.6, 1.0)
    tags = dict(base["tags"])
    tags.setdefault("food-provided", 0.15)   # everyone likes food a little
    tags.setdefault("virtual", -0.2)         # and being in the room
    return {"cat": cats, "sub": subs, "tag": tags, "src": dict(base["sources"]), "who": AUDIENCE[p.level]}


def make_profile(p: Person, known: dict[str, dict]) -> dict | None:
    """The picks, as the quiz and /profile save them. The quiz is two screens of taps
    (categories and "I'm a...", then timing and format); some refine on /profile later."""
    if p.behavior == "fresh":
        return None
    if p.behavior == "skipper":
        return {}
    base = PERSONAS[p.persona]
    quiz, refine = base["quiz"], base["refine"]
    rng = p.rng
    categories = list(quiz["categories"])
    if quiz["extra"] and rng.random() < 0.35:
        categories.append(rng.choice(quiz["extra"]))
    tags = [AUDIENCE[p.level]] + [t for t in quiz["tags"] if rng.random() < 0.7]
    profile: dict = {"categories": categories, "tags": tags}
    showcase = p.name in SHOWCASE
    if showcase or rng.random() < 0.55:
        subs = refine["subcategories"]
        profile["subcategories"] = rng.sample(subs, min(len(subs), rng.randint(2, 4)))
        if refine["sources"]:
            profile["sources"] = rng.sample(refine["sources"], rng.randint(1, len(refine["sources"])))
        profile["tags"] += [t for t in refine["tags"] if rng.random() < 0.6 and t not in profile["tags"]]
        if showcase or rng.random() < 0.5:
            if refine["less_categories"]:
                profile["less_categories"] = list(refine["less_categories"])
            if refine["less_subcategories"]:
                profile["less_subcategories"] = rng.sample(refine["less_subcategories"],
                                                           rng.randint(1, len(refine["less_subcategories"])))
    # Never a value in a field and its less_ twin (PUT /me/profile answers 422), never one
    # the taxonomy does not know.
    for field_, twin in (("categories", "less_categories"), ("subcategories", "less_subcategories")):
        if twin in profile:
            profile[twin] = [v for v in profile[twin] if v not in profile.get(field_, [])]
    kinds = {"categories": "category", "subcategories": "subcategory", "tags": "general",
             "less_categories": "category", "less_subcategories": "subcategory"}
    for key, kind in kinds.items():
        if key in profile:
            profile[key] = [v for v in dict.fromkeys(profile[key]) if known.get(v, {}).get("kind") == kind]
    return {k: v for k, v in profile.items() if v}


def affinity(p: Person, e: Event) -> float:
    """How much this person would want to go, before the day's mood (the pair noise)."""
    t = p.taste
    a = t["cat"].get(e.category, -0.2)
    a += 0.7 * sum(t["sub"].get(s, 0.0) for s in e.subs)
    a += 0.5 * sum(t["tag"].get(g, 0.0) for g in e.tags - AUDIENCE_TAGS)
    audience = e.tags & AUDIENCE_TAGS
    if t["who"] in audience:
        a += 0.3
    elif "families-kids" in audience:
        a -= 0.8
    elif audience:
        a -= 0.25
    a += 0.6 * t["src"].get(e.source, 0.0)
    return a + e.appeal


# -- the simulation ------------------------------------------------------------------------------

@dataclass
class World:
    now: datetime
    people: list[Person]
    events: list[Event]
    by_id: dict = field(default_factory=dict)
    decided: dict = field(default_factory=dict)        # (uid, eid) -> going | interested | like | dislike
    going_at: dict = field(default_factory=lambda: defaultdict(dict))   # eid -> {uid: when}
    shown: Counter = field(default_factory=Counter)
    saves: Counter = field(default_factory=Counter)
    rsvps: list = field(default_factory=list)          # (uid, eid, status, when)
    interactions: list = field(default_factory=list)   # (uid, eid, action, when)
    signals: list = field(default_factory=list)        # (uid, eid, kind, ms, surface, position, when)
    noise: dict = field(default_factory=dict)

    def pair_noise(self, p: Person, e: Event) -> float:
        key = (p.id, e.id)
        if key not in self.noise:
            self.noise[key] = random.Random(f"{SEED}:{p.username}:{e.id}").gauss(0, 0.55)
        return self.noise[key]

    def friends_going(self, p: Person, e: Event, when: datetime) -> int:
        going = self.going_at.get(e.id, {})
        return sum(1 for f in p.friends if f in going and going[f] <= when)

    def decide(self, p: Person, e: Event, what: str, when: datetime) -> None:
        """One decision, written the way the app writes it (decisions.js): I'll go and Maybe
        are the RSVP plus the heart; the heart alone is a like; Not for me is a dislike."""
        self.decided[(p.id, e.id)] = what
        if what in ("going", "interested"):
            self.rsvps.append((p.id, e.id, what, when))
            self.interactions.append((p.id, e.id, "like", when))
            self.saves[e.id] += 1
            if what == "going":
                self.going_at[e.id][p.id] = when
        elif what == "like":
            self.interactions.append((p.id, e.id, "like", when))
            self.saves[e.id] += 1
        else:
            self.interactions.append((p.id, e.id, "dislike", when))


def plan_for(p: Person, e: Event, what: str) -> str:
    """I'll go on an event that started before they joined (an exhibition running since
    the autumn) becomes a Maybe: the Recap counts an event in the month it started, and
    would list a month from before they joined."""
    return "interested" if what == "going" and e.start < p.joined else what


def session_times(p: Person, now: datetime) -> list[tuple[datetime, str]]:
    """When they opened the app: a first visit right after joining, then about
    `sessions` a week, mostly at lunch and in the evening (New York time)."""
    h = p.habits
    if h["sessions"] <= 0:
        return []
    weeks = max((now - p.joined).total_seconds() / (7 * 86400), 0)
    n = max(1, int(round(p.rng.gauss(h["sessions"] * weeks, math.sqrt(h["sessions"] * weeks + 1)))))
    hours = list(range(24))
    weights = [0.1, 0.05, 0, 0, 0, 0, 0.1, 0.4, 0.8, 1, 1, 1.2, 2, 1.6, 1, 1, 1.2, 1.6, 2, 2.2, 2.4, 2.3, 1.8, 0.8]
    out = [(p.joined + timedelta(minutes=p.rng.uniform(2, 15)), "deck")]
    span = (now - p.joined).total_seconds()
    for _ in range(n - 1):
        day = p.joined + timedelta(seconds=p.rng.uniform(0, span))
        local = day.astimezone(recap.LOCAL_TZ).replace(hour=p.rng.choices(hours, weights)[0],
                                                       minute=p.rng.randint(0, 59))
        when = local.astimezone(timezone.utc)
        # A visit lasts up to a quarter of an hour, and all of it must be in the past.
        if p.joined < when < now - timedelta(minutes=40):
            out.append((when, "catalog" if p.rng.random() < h["catalog"] else "deck"))
    return sorted(out)


def _sample(rng: random.Random, items: list, weights: list[float], k: int) -> list:
    """k items without replacement, each in proportion to its weight (Efraimidis-Spirakis)."""
    keyed = sorted(((rng.random() ** (1.0 / max(w, 1e-9)), i) for i, w in zip(items, weights)),
                   key=lambda x: -x[0])
    return [i for _, i in keyed[:k]]


def window(world: World, t: datetime, ahead: timedelta) -> list[Event]:
    return [e for e in world.events
            if (t + timedelta(hours=1) <= e.start <= t + ahead)
            or (e.ongoing and e.start <= t and (e.end or e.start) > t + timedelta(hours=6))]


def deck_visit(world: World, p: Person, t: datetime) -> None:
    """One visit to Discover: cards one at a time, in roughly the order the ranking would
    give (what they like, what friends are going to, what is soon), each card an
    impression, a dwell and then a decision or a pass, as the deck reports them."""
    h, rng = p.habits, p.rng
    pool = [e for e in window(world, t, DECK_AHEAD)
            if (p.id, e.id) not in world.decided and world.shown[(p.id, e.id)] < 2]
    if not pool:
        return
    k = rng.randint(*h["cards"])
    weights = [math.exp(0.8 * affinity(p, e) + 0.5 * min(world.friends_going(p, e, t), 3)
                        + 0.06 * min(world.saves[e.id], 10) - max((e.start - t).days, 0) / 25) for e in pool]
    clock = t
    for position, e in enumerate(_sample(rng, pool, weights, k)):
        world.shown[(p.id, e.id)] += 1
        a = affinity(p, e) + world.pair_noise(p, e)
        friends = world.friends_going(p, e, clock)
        world.signals.append((p.id, e.id, "impression", None, "deck", position, clock))
        # A heart for about one card in six: the deck already leans to what they like.
        like_p = 0.40 * sigmoid(1.6 * (a + 0.35 * min(friends, 2) - h["like_bar"] - 0.9))
        if p.behavior == "lurker":
            like_p = 0.0
        if rng.random() < like_p:
            dwell = rng.uniform(5, 28)
            if rng.random() < 0.5:
                world.signals.append((p.id, e.id, "detail", None, "deck", None, clock + timedelta(seconds=2)))
            if rng.random() < 0.2:
                world.signals.append((p.id, e.id, "link", None, "deck", position, clock + timedelta(seconds=4)))
            go_p = h["go"] + 0.12 * min(friends, 2)
            if e.start - clock > FAR:
                go_p *= 0.5   # weeks away: a Maybe or a heart for now, more often than not
            r = rng.random()
            what = plan_for(p, e, "going" if r < go_p else "interested" if r < go_p + h["maybe"] else "like")
            when = clock + timedelta(seconds=dwell)
            world.decide(p, e, what, when)
            if what == "going":
                bring_friends(world, p, e, when)
        elif rng.random() < h["dislike"] * sigmoid(1.6 * (0.6 - a)):
            dwell = rng.uniform(1.2, 5)
            world.decide(p, e, "dislike", clock + timedelta(seconds=dwell))
        elif p.behavior == "lurker" and a > 1.0:
            # A lurker never saves, but reads what they like: long looks and the details,
            # which is all the ranking has to learn from ("You've been looking at ...").
            dwell = rng.uniform(8, 35)
            if rng.random() < 0.35:
                world.signals.append((p.id, e.id, "detail", None, "deck", None, clock + timedelta(seconds=2)))
        else:
            dwell = min(max(rng.lognormvariate(math.log(2.6) + 0.3 * a, 0.6), 0.5), 50)
            if 1.0 <= dwell <= 4.0:
                world.signals.append((p.id, e.id, "pass", None, "deck", position, clock + timedelta(seconds=dwell)))
            elif a > 0.6 and rng.random() < 0.2:
                world.signals.append((p.id, e.id, "detail", None, "deck", None, clock + timedelta(seconds=2)))
        world.signals.append((p.id, e.id, "dwell", int(dwell * 1000), "deck", position, clock + timedelta(seconds=dwell)))
        clock += timedelta(seconds=dwell + rng.uniform(0.3, 1.5))


def catalog_visit(world: World, p: Person, t: datetime) -> None:
    """One visit to Catalog's list: a screenful of tiles by date (logged, not evidence),
    then the few they open (a detail from the panel, which is) and decide on there."""
    h, rng = p.habits, p.rng
    pool = sorted(window(world, t, CATALOG_AHEAD), key=lambda e: (e.start, e.id))
    seen = pool[:rng.randint(15, 40)]
    for position, e in enumerate(seen):
        world.signals.append((p.id, e.id, "impression", None, "catalog", position, t + timedelta(seconds=position)))
    undecided = [e for e in seen if (p.id, e.id) not in world.decided]
    scored = sorted(undecided, key=lambda e: -(affinity(p, e) + world.pair_noise(p, e) + rng.gauss(0, 0.3)))
    clock = t + timedelta(seconds=len(seen) + 5)
    for e in scored[:rng.randint(0, 3)]:
        a = affinity(p, e) + world.pair_noise(p, e)
        if a < h["like_bar"] - 0.4:
            break
        world.signals.append((p.id, e.id, "detail", None, "panel", None, clock))
        if rng.random() < 0.25:
            world.signals.append((p.id, e.id, "link", None, "panel", None, clock + timedelta(seconds=6)))
        if p.behavior != "lurker" and rng.random() < 0.45 * sigmoid(1.6 * (a - h["like_bar"])):
            r = rng.random()
            what = plan_for(p, e, "going" if r < h["go"] else "interested" if r < h["go"] + h["maybe"] else "like")
            world.decide(p, e, what, clock + timedelta(seconds=15))
            if what == "going":
                bring_friends(world, p, e, clock + timedelta(seconds=15))
        clock += timedelta(seconds=rng.uniform(20, 90))


def bring_friends(world: World, p: Person, e: Event, when: datetime) -> None:
    """Now and then a Going brings a friend along ("come with me?"): a friend from the same
    group who has not decided on it and does not mind that kind of thing. One step only,
    so a whole house never ends up at one talk."""
    for fid in sorted(p.friends):
        f = world.by_id[fid]
        if not f.active or f.behavior == "lurker" or (fid, e.id) in world.decided:
            continue
        chance = 0.07 if f.cohort == p.cohort else 0.025
        if affinity(f, e) > -0.2 and f.rng.random() < chance:
            at = when + timedelta(hours=f.rng.uniform(0.5, 30))
            if at < min(e.start - timedelta(minutes=30), world.now - timedelta(minutes=5)) and at > f.joined:
                world.decide(f, e, "going", at)


def top_up(world: World, p: Person, events: list[Event], target: int, *, friends_along: bool,
           min_affinity: float = 0.0) -> int:
    """A showcase account that the dice left short of `target` Going events in `events`
    gets the ones it likes best, decided a day or more before each one; fewer rather than
    one it would not want (`min_affinity`)."""
    have = [e for e in events if world.decided.get((p.id, e.id)) == "going"]
    added = 0
    for e in sorted((e for e in events if (p.id, e.id) not in world.decided and e.timed),
                    key=lambda e: -(affinity(p, e) + world.pair_noise(p, e))):
        if len(have) + added >= target or affinity(p, e) + world.pair_noise(p, e) < min_affinity:
            break
        latest = min(e.start - timedelta(hours=6), world.now - timedelta(hours=1))
        earliest = max(p.joined + timedelta(hours=1), e.start - timedelta(days=8))
        if latest <= earliest:
            continue
        when = earliest + (latest - earliest) * p.rng.uniform(0.3, 0.95)
        world.signals.append((p.id, e.id, "impression", None, "deck", p.rng.randint(0, 8), when - timedelta(seconds=14)))
        world.signals.append((p.id, e.id, "dwell", p.rng.randint(6000, 24000), "deck", 0, when))
        world.decide(p, e, "going", when)
        if friends_along:
            bring_friends(world, p, e, when)
        added += 1
    return added


def make_friends(people: list[Person], now: datetime) -> tuple[list, list]:
    """Accepted friendships, dense inside a group and sparse across groups, and pending
    requests. Returns (accepted, pending): accepted as (requester, other, asked_at,
    accepted_at), pending as (requester, other, asked_at)."""
    rng = random.Random(f"{SEED}:friends")
    by_name = {p.name: p for p in people}
    social = [p for p in people if p.behavior != "fresh"]
    accepted: dict[tuple[int, int], tuple] = {}

    def link(a: Person, b: Person, asked: datetime | None = None) -> None:
        if a.id == b.id or db.pair(a.id, b.id) in accepted:
            return
        later = max(a.joined, b.joined)
        asked = max(asked or later + timedelta(hours=rng.uniform(1, 24 * 5)), later + timedelta(minutes=20))
        asked = min(asked, now - timedelta(hours=2))
        answered = min(asked + timedelta(hours=rng.uniform(0.2, 30)), now - timedelta(hours=1))
        accepted[db.pair(a.id, b.id)] = (a, b, asked, answered)
        a.friends.add(b.id)
        b.friends.add(a.id)

    for i, a in enumerate(social):
        for b in social[i + 1:]:
            same = a.cohort == b.cohort
            if same:
                chance = 0.5 if len([p for p in social if p.cohort == a.cohort]) < 9 else 0.38
            elif a.level == b.level == "undergrad":
                chance = 0.04
            elif a.level == b.level:
                chance = 0.03
            else:
                chance = 0.012
            if a.behavior == "newcomer" or b.behavior == "newcomer":
                chance *= 0.25
            if rng.random() < chance:
                link(a, b)

    # The showcases get the friends a demo needs.
    priya = by_name["Priya Raman"]
    for p in social:
        if p.cohort == "adams" and p.behavior != "newcomer" and rng.random() < 0.8:
            link(priya, p)
        if p.cohort in ("canaday", "eliot", "winthrop") and rng.random() < 0.18:
            link(priya, p)
    for name, cohorts, share in (("Jordan Okafor", ("seas",), 0.85), ("Sofia Marquez", ("hbs", "hks"), 0.6),
                                 ("Ethan Liu", ("hks", "climate"), 0.6), ("Sam Whitfield", ("lowell",), 0.5)):
        who = by_name[name]
        for p in social:
            if p.cohort in cohorts and p.behavior != "newcomer" and rng.random() < share:
                link(who, p)
    hana = by_name["Hana Kobayashi"]
    for p in [p for p in social if p.cohort == "winthrop" and p.active][:2]:
        link(hana, p, hana.joined + timedelta(hours=3))

    # Pending requests: two waiting on Priya, one she sent, one waiting on brand-new Leo,
    # and a scatter elsewhere (the Social tab's badge and its requests list).
    pending: dict[tuple[int, int], tuple] = {}

    def ask(a: Person, b: Person, when: datetime | None = None) -> None:
        key = db.pair(a.id, b.id)
        if a.id == b.id or key in accepted or key in pending:
            return
        when = when or max(a.joined, b.joined) + timedelta(hours=rng.uniform(1, 72))
        pending[key] = (a, b, min(when, now - timedelta(minutes=30)))

    strangers = [p for p in social if p.id not in priya.friends and p.id != priya.id and p.active]
    for p in rng.sample([p for p in strangers if p.level == "undergrad"], 2):
        ask(p, priya, now - timedelta(days=rng.uniform(0.2, 2)))
    ask(priya, rng.choice([p for p in strangers if p.level == "grad"]), now - timedelta(days=1.5))
    leo = by_name["Leo Brennan"]
    ask(by_name["Ella Murphy"], leo, now - timedelta(minutes=40))
    others = [p for p in social if p.active and p.name not in SHOWCASE]
    for _ in range(18):
        a, b = rng.sample(others, 2)
        ask(a, b)
    return list(accepted.values()), list(pending.values())


# -- writing -------------------------------------------------------------------------------------

def demo_user_ids(conn) -> list[int]:
    """The roster's accounts, matched on username and email together, so no one else's
    account is ever touched (another example.edu test account, say)."""
    roster = make_roster()
    return [r["id"] for r in conn.execute(
        "SELECT u.id FROM users u JOIN unnest(%s::text[], %s::text[]) AS r(username, email)"
        " ON u.username = r.username AND u.email = r.email",
        ([r["username"] for r in roster], [r["email"] for r in roster]))]


def remove_accounts(conn) -> int:
    """Delete every demo account and everything that points at them, found from the foreign
    keys (seed_recap_demo.remove), so a table added later is covered too."""
    ids = demo_user_ids(conn)
    if not ids:
        return 0
    refs = conn.execute(
        """
        SELECT c.conrelid::regclass::text AS tbl, a.attname AS col
        FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
        WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass
        """).fetchall()
    for ref in refs:
        conn.execute(sql.SQL("DELETE FROM {} WHERE {} = ANY(%s)").format(
            sql.Identifier(ref["tbl"]), sql.Identifier(ref["col"])), (ids,))
    conn.execute("DELETE FROM users WHERE id = ANY(%s)", (ids,))
    return len(ids)


def copy_rows(conn, table: str, columns: tuple[str, ...], rows) -> None:
    with conn.cursor() as cur:
        with cur.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(
                sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns)))) as copy:
            for row in rows:
                copy.write_row(row)


def this_month(now: datetime) -> recap.Period:
    """The Recap's month now (New York time), the one the showcases' recaps open on."""
    local = now.astimezone(recap.LOCAL_TZ)
    return recap.parse_period(f"{local.year:04d}-{local.month:02d}", now)


def seed(conn, accounts: list[dict], now: datetime) -> dict:
    removed = remove_accounts(conn)
    # Whatever still has one of the roster's usernames or emails is someone else's account.
    taken = sorted(r["username"] for r in conn.execute(
        "SELECT username FROM users WHERE username = ANY(%s) OR email = ANY(%s)",
        ([a["username"] for a in accounts], [a["email"] for a in accounts])))
    if taken:
        sys.exit(f"{len(taken)} of the roster's usernames or emails belong to accounts this script did not "
                 f"make ({', '.join(taken[:5])}): nothing was written.")

    known = db.tag_index(conn)
    vocabulary = defaultdict(list)
    for slug, row in sorted(known.items()):
        vocabulary[row["kind"]].append(slug)
    validator = _validator("profile.schema.json")

    people = [Person(**{k: a[k] for k in ("username", "email", "password", "name", "persona", "cohort",
                                           "behavior", "note")}) for a in accounts]
    for p in people:
        p.rng = random.Random(f"{SEED}:{p.username}")
        p.joined = join_date(p, now)
        p.habits = BEHAVIORS[p.behavior]
        p.taste = make_taste(p, vocabulary)
        p.profile = make_profile(p, known)
        if p.profile is not None:
            problems = [e.message for e in validator.iter_errors(p.profile)]
            if problems:
                sys.exit(f"{p.username}: the profile does not validate: {problems[0]}")
        onboarded = p.joined + timedelta(minutes=p.rng.uniform(2, 6)) if p.profile is not None else None
        p.id = conn.execute(
            "INSERT INTO users (email, username, password_hash, created_at, onboarded_at, profile, profile_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (p.email, p.username, hasher.hash(p.password), p.joined, onboarded,
             db.Jsonb(p.profile or {}), onboarded)).fetchone()["id"]

    accepted, pending = make_friends(people, now)
    conn.cursor().executemany(
        "INSERT INTO friendships (user_lo, user_hi, requested_by, status, created_at, responded_at)"
        " VALUES (%s, %s, %s, 'accepted', %s, %s)",
        [(*db.pair(a.id, b.id), a.id, asked, answered) for a, b, asked, answered in accepted])
    conn.cursor().executemany(
        "INSERT INTO friendships (user_lo, user_hi, requested_by, status, created_at)"
        " VALUES (%s, %s, %s, 'pending', %s)",
        [(*db.pair(a.id, b.id), a.id, when) for a, b, when in pending])

    events = load_events(conn)
    world = World(now=now, people=people, events=events, by_id={p.id: p for p in people})
    visits = sorted((when, p.id, kind) for p in people if p.active for when, kind in session_times(p, now))
    for when, uid, kind in visits:
        (deck_visit if kind == "deck" else catalog_visit)(world, world.by_id[uid], when)

    # The showcases' guarantees, whatever the dice did: Priya has been to a good few things
    # this month and has plans; the other showcase students have a few of each.
    month = this_month(now)
    by_name = {p.name: p for p in people}
    started = [e for e in events if month.start <= e.start <= now - timedelta(minutes=30)]
    upcoming = [e for e in events if now + timedelta(hours=3) < e.start <= now + timedelta(days=45)]
    top_up(world, by_name["Priya Raman"], started, 8, friends_along=True)
    top_up(world, by_name["Priya Raman"], upcoming, 6, friends_along=True)
    for name in ("Jordan Okafor", "Sofia Marquez", "Ethan Liu"):
        top_up(world, by_name[name], started, 4, friends_along=True)
        top_up(world, by_name[name], upcoming, 4, friends_along=True)

    rsvps = [(u, e, s, w, w) for u, e, s, w in world.rsvps]
    copy_rows(conn, "rsvps", ("user_id", "event_id", "status", "created_at", "updated_at"), rsvps)
    copy_rows(conn, "interactions", ("user_id", "event_id", "action", "created_at"), world.interactions)
    copy_rows(conn, "event_signals", ("user_id", "event_id", "kind", "ms", "surface", "position", "created_at"),
              world.signals)
    for p in people:
        ranking.rebuild(conn, p.id, now)
    return {"removed": removed, "people": people, "world": world, "accepted": accepted, "pending": pending,
            "month": month}


def report(out: dict, now: datetime) -> None:
    world, people = out["world"], out["people"]
    if out["removed"]:
        print(f"Replaced {out['removed']} demo accounts from an earlier run.")
    onboarded = sum(1 for p in people if p.profile is not None)
    print(f"Made {len(people)} demo accounts: {onboarded} onboarded, {len(people) - onboarded} waiting at the quiz.")
    print(f"Friendships: {len(out['accepted'])} accepted, {len(out['pending'])} pending requests.")
    by_event = {e.id: e for e in world.events}
    status = Counter((s, "started" if by_event[e].start <= now else "upcoming") for _, e, s, _ in world.rsvps)
    actions = Counter(a for _, _, a, _ in world.interactions)
    kinds = Counter(k for _, _, k, *_ in world.signals)
    print(f"Decisions: going {status[('going', 'started')]} started + {status[('going', 'upcoming')]} upcoming, "
          f"maybe {status[('interested', 'started')] + status[('interested', 'upcoming')]}, "
          f"hearts {actions['like']}, not for me {actions['dislike']}.")
    months = Counter(by_event[e].start.astimezone(recap.LOCAL_TZ).strftime("%Y-%m")
                     for _, e, s, _ in world.rsvps if s == "going")
    print("Going, by the event's month: " + ", ".join(f"{m} {n}" for m, n in sorted(months.items())) + ".")
    print("Signals: " + ", ".join(f"{k} {n}" for k, n in kinds.most_common()) + f" ({len(world.signals)} in all).")
    popular = sum(1 for e in world.events if e.start > now and world.saves[e.id] >= ranking.POPULAR_MIN_SAVES)
    print(f"Upcoming events saved by {ranking.POPULAR_MIN_SAVES}+ demo accounts (Popular on campus): {popular}.")
    period = out["month"]
    went = Counter(u for u, e, s, _ in world.rsvps if s == "going" and period.start <= by_event[e].start < period.end
                   and by_event[e].start <= now)
    print(f"\n{period.label} so far: {sum(1 for p in people if went[p.id])} accounts went somewhere, "
          f"median {sorted(went.values())[len(went) // 2] if went else 0} events.")
    print("\nShowcase accounts (passwords in the CSV):")
    for p in people:
        if p.name not in SHOWCASE:
            continue
        mine = [(by_event[e], s) for u, e, s, _ in world.rsvps if u == p.id]
        coming = sum(1 for e, s in mine if s == "going" and e.start > now)
        incoming = sum(1 for a, b, _ in out["pending"] if b.id == p.id)
        print(f"  {p.username:<15} {p.email:<28} went {went[p.id]:>2} in {period.label}, {coming} coming up, "
              f"{len(p.friends)} friends, {incoming} requests waiting. {p.note}")


def _serving_model(conn) -> dict | None:
    """The engagement_models row whose weights serve now (following a rollback row to the
    model it restored), or None while the priors serve."""
    row = conn.execute("SELECT id, trained_at, metrics FROM engagement_models WHERE status = 'deployed'"
                       " ORDER BY id DESC LIMIT 1").fetchone()
    meta = (row or {}).get("metrics") or {}
    if row is None or "rollback_to" not in meta:
        return row
    if meta["rollback_to"] is None:
        return None
    return conn.execute("SELECT id, trained_at, metrics FROM engagement_models WHERE id = %s",
                        (meta["rollback_to"],)).fetchone()


def reset_model(conn, since: datetime, now: datetime) -> list[str]:
    """Roll the engagement model back past every fit trained since `since` (when the first
    demo account was made): those learned from the demo's signals. ranking.rollback goes
    one deployed model back each time, to the priors when there is none older."""
    steps = []
    for _ in range(50):
        serving = _serving_model(conn)
        if serving is None or serving["trained_at"] < since:
            break
        steps.append(ranking.rollback(conn, now=now)["reason"])
    return steps


def check(conn, now: datetime) -> None:
    """What the showcase accounts see now, read the way the API reads it (the same calls
    as /me, /feed, /me/plans, /friends/plans, /me/recap and /me/taste), so a deployment
    can be checked without signing in as anyone."""
    ids = demo_user_ids(conn)
    print(f"{len(ids)} of the roster's {len(ROSTER)} accounts are here.")
    if not ids:
        return
    stats = conn.execute(
        """
        SELECT (SELECT count(*) FROM rsvps WHERE user_id = ANY(%(ids)s)) AS rsvps,
               (SELECT count(*) FROM interactions WHERE user_id = ANY(%(ids)s)) AS interactions,
               (SELECT count(*) FROM event_signals WHERE user_id = ANY(%(ids)s)) AS signals,
               (SELECT count(*) FROM friendships WHERE user_lo = ANY(%(ids)s) OR user_hi = ANY(%(ids)s)) AS friendships
        """, {"ids": ids}).fetchone()
    print("Their rows: " + ", ".join(f"{k} {v}" for k, v in stats.items()) + ".")
    users = {r["username"]: r for r in conn.execute("SELECT * FROM users WHERE id = ANY(%s)", (ids,))}
    for show in SHOWCASE.values():
        user = users.get(show["username"])
        if user is None:
            print(f"\n{show['username']}: missing")
            continue
        uid = user["id"]
        requests = db.list_requests(conn, uid)
        incoming = sum(1 for r in requests if r["direction"] == "incoming")
        print(f"\n{user['username']} <{user['email']}>: "
              f"{'onboarded' if user['onboarded_at'] else 'not onboarded (signing in opens the quiz)'}, "
              f"{len(db.list_friends(conn, uid))} friends, {incoming} requests waiting, {len(requests) - incoming} sent")
        if user["onboarded_at"] is None:
            continue
        rows, personalized = ranking.ranked_page(conn, uid, db.feed_rows(conn, uid), tier_rows=None)
        tiers = Counter(r.get("match") for r in rows)
        print(f"  Discover: {len(rows)} cards, personalized {personalized}, tiers "
              + ", ".join(f"{k} {n}" for k, n in tiers.most_common()))
        for r in rows[:3]:
            why = next((x.get("label") for x in r.get("reasons") or [] if x.get("label")), "")
            going = ", ".join("@" + f["username"] for f in r.get("friends_going_json") or [])
            print(f"    {r['title'][:50]:<50} {r.get('match') or '-':<4} {why}" + (f" ({going} going)" if going else ""))
        plans = db.my_plan_rows(conn, uid)
        kinds = Counter(r.get("rsvp_status") or "heart" for r in plans)
        print(f"  Saved: {len(plans)} (" + ", ".join(f"{k} {n}" for k, n in kinds.most_common())
              + f"); Social, friends' plans: {len(db.friend_plan_rows(conn, uid))}")
        period = recap.parse_period(None, now, joined=user["created_at"])
        rec = recap.build(conn, user, period, now)
        totals, rank = rec.get("totals") or {}, rec.get("rank") or {}
        print(f"  Recap ({period.label}): went to {totals.get('went')}, {totals.get('places')} places, "
              f"{totals.get('with_friends')} with friends; {(rec.get('persona') or {}).get('name')}; "
              f"percentile {rank.get('percentile')} of {rank.get('population')}")
        summary = (written_profile.taste_profile(conn, uid).get("summary") or "").splitlines()
        print(f"  Taste: {' '.join(summary[:2])}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    mk = sub.add_parser("make-accounts", help="write the roster with new passwords to a CSV file")
    mk.add_argument("--out", type=Path, required=True)
    mk.add_argument("--force", action="store_true", help="replace an existing file (new passwords)")
    sd = sub.add_parser("seed", help="make the accounts, their friends and their history")
    sd.add_argument("--accounts", type=Path, required=True)
    sd.add_argument("--dry-run", action="store_true", help="do it all, print the report, then roll back")
    sd.add_argument("--no-offline", action="store_true", help="skip the nightly pass afterwards")
    sub.add_parser("check", help="what the showcase accounts see now, read as the API reads it")
    rm = sub.add_parser("remove", help="delete every demo account and what points at them")
    rm.add_argument("--dry-run", action="store_true", help="say what would go, then roll back")
    rm.add_argument("--keep-model", action="store_true",
                    help="keep any engagement model fit while the demo accounts were here")
    rm.add_argument("--no-offline", action="store_true", help="skip the nightly pass afterwards")
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)

    if args.command == "make-accounts":
        return make_accounts(args.out, args.force)
    if args.command == "check":
        with db.connect() as conn:
            check(conn, now)
            conn.rollback()   # it only reads; nothing to keep
        return 0
    if args.command == "remove":
        with db.connect() as conn:
            ids = demo_user_ids(conn)
            since = conn.execute("SELECT min(created_at) AS t FROM users WHERE id = ANY(%s)", (ids,)).fetchone()["t"]
            removed = remove_accounts(conn)
            steps = reset_model(conn, since, now) if since is not None and not args.keep_model else []
            print(f"Removed {removed} demo accounts and everything that pointed at them.")
            for step in steps:
                print(f"Engagement model: {step} (it was fit while the demo accounts were here).")
            if args.dry_run:
                conn.rollback()
                print("Dry run: rolled back, nothing was deleted.")
                return 0
    else:
        accounts = read_accounts(args.accounts)
        with db.connect() as conn:
            out = seed(conn, accounts, now)
            report(out, now)
            if args.dry_run:
                conn.rollback()
                print("\nDry run: rolled back, nothing was written.")
                return 0
    if not args.no_offline:
        # The nightly pass, now rather than at 07:55 UTC: the crowd's tastes, tag similarity
        # and neighbours (Popular on campus, people like you) follow the accounts.
        with db.connect() as conn:
            summary = ranking.offline(conn, now)
        model = summary.get("model") or {}
        print(f"\nNightly pass: {summary['rebuild']['users']} users rebuilt, {summary['population_tags']} crowd "
              f"tastes, {summary['neighbour_links']} neighbour links; engagement model: "
              f"{model.get('status') or model.get('reason') or 'not retrained'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
