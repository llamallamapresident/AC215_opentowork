"""contracts/fixtures/targets.json itself: it loads the way a run loads it, and every
target carries the short label users see.

The other tests build their own small target lists; this one guards the shared file,
which people edit by hand and `--accept` appends to. The label is checked here rather
than required by target.schema.json because the crawler and --discover cannot know it:
a person names a source when accepting it, and this test is the reminder.
"""
import config
from targets import load_targets

# The shared file, not config.TARGETS_FILE: a developer's .env may point that at
# crawler output, and this test is about the file every service reads.
SHARED_TARGETS = config.CONTRACTS_DIR / "fixtures" / "targets.json"
LABEL_MAX = 40   # target.schema.json `label` maxLength


def test_the_shared_targets_file_loads_through_the_extractors_loader():
    # load_targets validates every entry against target.schema.json, checks the time
    # zones, refuses a duplicate target, and builds a Target from each entry, so an
    # entry with a field the extractor does not know fails here, not on the next run.
    targets = load_targets(SHARED_TARGETS)
    assert targets, f"{SHARED_TARGETS} lists no targets"
    # Target.to_json keeps the label, so failed.json and --heal proposals write it back.
    assert all(t.to_json().get("label") == t.label for t in targets)


def test_every_target_has_a_short_label():
    targets = load_targets(SHARED_TARGETS)
    missing = [t.source_id for t in targets if not (t.label or "").strip()]
    assert not missing, (
        f"no label for {missing}: give each one a short display name in {SHARED_TARGETS.name} "
        f"(at most {LABEL_MAX} characters, the name users see, like \"Harvard SEAS\")")
    too_long = {t.source_id: t.label for t in targets if len(t.label) > LABEL_MAX}
    assert not too_long, f"labels over {LABEL_MAX} characters: {too_long}"
