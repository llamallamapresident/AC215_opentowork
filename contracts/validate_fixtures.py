"""Validate the fixtures and the taxonomy against their schemas.

    fixtures/events.json   against event.schema.json
    fixtures/targets.json  against target.schema.json
    fixtures/profiles.json against profile.schema.json, plus its picks against
                           the taxonomy and the targets (a slug in a field or its
                           less_ twin must name a real category, subcategory,
                           general tag or source, and never be in both)
    taxonomy.json          against taxonomy.schema.json, plus the cross-checks
                           JSON Schema cannot express (unique slugs, known
                           groups, exactly one fallback category)

Run from anywhere:  python contracts/validate_fixtures.py
CI runs the same script on every push (.github/workflows/contracts.yml).
Exits non-zero on any invalid record, a duplicate (source_id, external_id),
a duplicate target, or a broken taxonomy.
"""
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
schema = json.loads((HERE / "event.schema.json").read_text(encoding="utf-8"))
events = json.loads((HERE / "fixtures" / "events.json").read_text(encoding="utf-8"))

validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)

errors = 0
seen = set()
for i, event in enumerate(events):
    for err in validator.iter_errors(event):
        path = "/".join(str(p) for p in err.absolute_path) or "(root)"
        print(f"event[{i}] {event.get('external_id', '?')}: {path}: {err.message}")
        errors += 1
    key = (event.get("source_id"), event.get("external_id"))
    if key in seen:
        print(f"event[{i}]: duplicate (source_id, external_id) {key}")
        errors += 1
    seen.add(key)

target_schema = json.loads((HERE / "target.schema.json").read_text(encoding="utf-8"))
targets = json.loads((HERE / "fixtures" / "targets.json").read_text(encoding="utf-8"))
target_validator = Draft202012Validator(target_schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
seen_targets = set()
for i, target in enumerate(targets):
    for err in target_validator.iter_errors(target):
        path = "/".join(str(p) for p in err.absolute_path) or "(root)"
        print(f"target[{i}] {target.get('source_id', '?')}: {path}: {err.message}")
        errors += 1
    key = (target.get("source_id"), target.get("url"))
    if key in seen_targets:
        print(f"target[{i}]: duplicate (source_id, url) {key}")
        errors += 1
    seen_targets.add(key)

profile_schema = json.loads((HERE / "profile.schema.json").read_text(encoding="utf-8"))
profiles = json.loads((HERE / "fixtures" / "profiles.json").read_text(encoding="utf-8"))
profile_validator = Draft202012Validator(profile_schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
for i, profile in enumerate(profiles):
    for err in profile_validator.iter_errors(profile):
        path = "/".join(str(p) for p in err.absolute_path) or "(root)"
        print(f"profile[{i}]: {path}: {err.message}")
        errors += 1

taxonomy_schema = json.loads((HERE / "taxonomy.schema.json").read_text(encoding="utf-8"))
taxonomy = json.loads((HERE / "taxonomy.json").read_text(encoding="utf-8"))
taxonomy_validator = Draft202012Validator(taxonomy_schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
taxonomy_errors = 0
for err in taxonomy_validator.iter_errors(taxonomy):
    path = "/".join(str(p) for p in err.absolute_path) or "(root)"
    print(f"taxonomy: {path}: {err.message}")
    taxonomy_errors += 1

if not taxonomy_errors:
    # Cross-checks. Slugs must be unique across categories, subcategories, and
    # general tags because the backend stores them in one table and the API
    # filters by bare slug.
    seen_slugs: dict[str, str] = {}
    fallbacks = 0
    for category in taxonomy["categories"]:
        fallbacks += bool(category.get("fallback"))
        for tag, where in [(category, "category")] + [(s, f"subcategory of {category['slug']}")
                                                       for s in category["subcategories"]]:
            if tag["slug"] in seen_slugs:
                print(f"taxonomy: slug {tag['slug']!r} ({where}) already used as {seen_slugs[tag['slug']]}")
                taxonomy_errors += 1
            seen_slugs[tag["slug"]] = where
    for tag in taxonomy["general"]:
        if tag["slug"] in seen_slugs:
            print(f"taxonomy: slug {tag['slug']!r} (general) already used as {seen_slugs[tag['slug']]}")
            taxonomy_errors += 1
        seen_slugs[tag["slug"]] = "general"
        if tag["group"] not in taxonomy["groups"]:
            print(f"taxonomy: general tag {tag['slug']!r} names unknown group {tag['group']!r}")
            taxonomy_errors += 1
    if fallbacks != 1:
        print(f"taxonomy: expected exactly one fallback category, found {fallbacks}")
        taxonomy_errors += 1
    tag_count = len(seen_slugs)
errors += taxonomy_errors

if not taxonomy_errors:
    # A profile's picks must name real things, of the kind the field says; a less_
    # twin holds the same kind as its field ("less of" career is still a category).
    # The schema can only check the spelling; the backend makes the same check on
    # PUT /me/profile (422 for a topic slug the taxonomy lacks). Fixture sources must
    # be real targets too, although the backend keeps an unknown one: these profiles
    # are ours, and a stale id here is a typo, not a retired target.
    picks = {
        "categories": ("category in taxonomy.json", {c["slug"] for c in taxonomy["categories"]}),
        "subcategories": ("subcategory in taxonomy.json",
                          {s["slug"] for c in taxonomy["categories"] for s in c["subcategories"]}),
        "tags": ("general tag in taxonomy.json", {t["slug"] for t in taxonomy["general"]}),
        "sources": ("source_id in fixtures/targets.json", {t["source_id"] for t in targets}),
    }
    for i, profile in enumerate(profiles):
        for field, (what, known) in picks.items():
            for name in (field, f"less_{field}"):
                for slug in profile.get(name, []):
                    if slug not in known:
                        print(f"profile[{i}]: {name}: {slug!r} is not a {what}")
                        errors += 1
            # More and less of the same thing at once says nothing, and the backend
            # refuses it (422), so a fixture must not show it.
            for slug in sorted(set(profile.get(field, [])) & set(profile.get(f"less_{field}", []))):
                print(f"profile[{i}]: {slug!r} is in both {field} and less_{field}")
                errors += 1

if errors:
    print(f"FAILED: {errors} problem(s) in {len(events)} events, {len(targets)} targets, "
          f"{len(profiles)} profiles, and the taxonomy")
    sys.exit(1)
print(f"OK: {len(events)} events valid against event.schema.json")
print(f"OK: {len(targets)} targets valid against target.schema.json")
print(f"OK: {len(profiles)} profiles valid against profile.schema.json, picks found in the taxonomy and targets, "
      "none both more and less")
print(f"OK: taxonomy v{taxonomy['version']} valid, {tag_count} tags in "
      f"{len(taxonomy['categories'])} categories and {len(taxonomy['groups'])} general groups")
