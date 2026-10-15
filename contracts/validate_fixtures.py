"""Validate the fixtures against their schemas.

    fixtures/events.json   against event.schema.json
    fixtures/targets.json  against target.schema.json

Run from anywhere:  python contracts/validate_fixtures.py
CI runs the same script on every push (.github/workflows/contracts.yml).
Exits non-zero on any invalid record, a duplicate (source_id, external_id),
or a duplicate target.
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

if errors:
    print(f"FAILED: {errors} problem(s) in {len(events)} events and {len(targets)} targets")
    sys.exit(1)
print(f"OK: {len(events)} events valid against event.schema.json")
print(f"OK: {len(targets)} targets valid against target.schema.json")
