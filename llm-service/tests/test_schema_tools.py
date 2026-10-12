"""Tests for the schema sanitizer and the stub-mode synthesizer.

Every schema here is deliberately unrelated to events. The gateway must work
with whatever schema a caller sends, so testing it against the project's own
event schema would hide a hardcoded assumption rather than expose it.
"""
import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import schema_tools  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]

LIBRARY_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://example.com/book.schema.json",
    "title": "Book",
    "type": "object",
    "properties": {
        "isbn": {"type": "string", "minLength": 10},
        "title": {"type": "string"},
        "homepage": {"type": ["string", "null"], "format": "uri"},
        "published_at": {"type": "string", "format": "date-time"},
        "genre": {"type": "string", "enum": ["fiction", "history", "poetry"]},
        "rating": {"type": ["number", "null"], "minimum": 0, "maximum": 5},
        "pages": {"type": "integer", "minimum": 1},
        "in_print": {"type": "boolean"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "publisher": {
            "type": ["object", "null"],
            "properties": {"name": {"type": "string"}, "city": {"type": "string"}},
            "additionalProperties": False,
        },
    },
    "required": ["isbn", "title", "published_at"],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------
# sanitize_for_gemini
# --------------------------------------------------------------------------

def test_sanitizer_removes_bookkeeping_keywords():
    sanitized, _ = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)
    for keyword in ("$schema", "$id", "title"):
        assert keyword not in sanitized


def test_sanitizer_drops_unsupported_format_but_keeps_date_time():
    sanitized, dropped = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)
    props = sanitized["properties"]

    assert "format" not in props["homepage"], "format: uri is not accepted upstream"
    assert props["published_at"]["format"] == "date-time"
    assert any("format=uri" in d for d in dropped)


def test_sanitizer_reports_every_dropped_constraint():
    """Dropped constraints must be reported, since each is something the model
    is no longer asked to honour."""
    _, dropped = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)
    joined = " ".join(dropped)

    assert "minLength" in joined
    assert "format=uri" in joined
    assert all(":" in entry for entry in dropped), "drops should name their path"


def test_sanitizer_drops_additional_properties_everywhere():
    """Gemini rejects the whole request with "Unknown name
    "additionalProperties" ... Cannot find field", including on nested
    objects. Confirmed against the live API on 2026-10-12.

    Dropping it lets the model invent extra fields, but the original schema
    still forbids them and responses are validated against that, so an
    invented field triggers the retry instead of reaching the caller.
    """
    sanitized, dropped = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)

    assert "additionalProperties" not in sanitized
    assert "additionalProperties" not in sanitized["properties"]["publisher"]
    assert sum("additionalProperties" in d for d in dropped) == 2, (
        "both the root and the nested object should be reported"
    )


def test_sanitizer_converts_nullable_unions():
    """["string", "null"] is JSON Schema's spelling; Gemini wants nullable."""
    sanitized, _ = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)
    homepage = sanitized["properties"]["homepage"]

    assert homepage["type"] == "string"
    assert homepage["nullable"] is True


def test_sanitizer_recurses_into_nested_objects_and_arrays():
    sanitized, _ = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)

    assert sanitized["properties"]["publisher"]["properties"]["name"]["type"] == "string"
    assert sanitized["properties"]["tags"]["items"]["type"] == "string"


def test_sanitizer_keeps_supported_constraints():
    sanitized, _ = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)
    props = sanitized["properties"]

    assert props["genre"]["enum"] == ["fiction", "history", "poetry"]
    assert props["rating"]["minimum"] == 0
    assert props["rating"]["maximum"] == 5
    assert sanitized["required"] == ["isbn", "title", "published_at"]


def test_sanitizer_output_contains_only_supported_keywords():
    """The point of the sanitizer: nothing Gemini would reject survives."""
    sanitized, _ = schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)
    allowed = schema_tools._SUPPORTED | {"format"}

    def walk(node, path="$"):
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            assert key in allowed, f"{path}: unsupported keyword {key!r} survived"
            if key == "properties":
                for name, sub in value.items():
                    walk(sub, f"{path}.{name}")
            elif key == "items":
                walk(value, f"{path}[]")
            elif key == "anyOf":
                for sub in value:
                    walk(sub, path)

    walk(sanitized)


def test_sanitizer_leaves_original_untouched():
    before = json.dumps(LIBRARY_SCHEMA, sort_keys=True)
    schema_tools.sanitize_for_gemini(LIBRARY_SCHEMA)
    assert json.dumps(LIBRARY_SCHEMA, sort_keys=True) == before


# --------------------------------------------------------------------------
# synthesize
# --------------------------------------------------------------------------

def test_synthesized_instance_validates_against_its_own_schema():
    instance = schema_tools.synthesize(LIBRARY_SCHEMA)
    validator = Draft202012Validator(
        LIBRARY_SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    assert list(validator.iter_errors(instance)) == []


def test_synthesize_populates_optional_properties_too():
    """A caller developing against stub mode should see a full record, not
    only the required fields."""
    instance = schema_tools.synthesize(LIBRARY_SCHEMA)
    assert set(instance) == set(LIBRARY_SCHEMA["properties"])


def test_synthesize_respects_enums_and_bounds():
    instance = schema_tools.synthesize(LIBRARY_SCHEMA)
    assert instance["genre"] == "fiction"
    assert 0 <= instance["rating"] <= 5
    assert instance["pages"] >= 1


def test_synthesize_handles_arrays_of_objects():
    schema = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "when": {"type": "string", "format": "date-time"}},
            "required": ["id", "when"],
        },
    }
    instance = schema_tools.synthesize(schema)
    assert list(Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    ).iter_errors(instance)) == []


def test_synthesize_handles_anyof():
    schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert isinstance(schema_tools.synthesize(schema), str)


def test_synthesize_tolerates_an_empty_schema():
    assert schema_tools.synthesize({}) is not None


# --------------------------------------------------------------------------
# The project's own schema, as a consumer rather than a special case
# --------------------------------------------------------------------------

@pytest.mark.skipif(
    not (REPO_ROOT / "contracts" / "event.schema.json").exists(),
    reason="contracts/ not available (llm-service builds from its own folder)",
)
def test_round_trip_on_the_real_event_schema():
    """The gateway has no event-specific code, but the event schema is the one
    we know will be used in anger, so it is worth exercising end to end."""
    schema = json.loads(
        (REPO_ROOT / "contracts" / "event.schema.json").read_text(encoding="utf-8")
    )

    sanitized, dropped = schema_tools.sanitize_for_gemini(schema)
    assert "$schema" not in sanitized
    assert any("format=uri" in d for d in dropped)

    # The real schema sets additionalProperties at the root and on `location`.
    # Either one surviving fails the whole request upstream.
    def has_additional_properties(node):
        if not isinstance(node, dict):
            return False
        if "additionalProperties" in node:
            return True
        return any(
            has_additional_properties(v)
            for key, value in node.items()
            for v in (value.values() if key == "properties" else [value])
        )

    assert not has_additional_properties(sanitized)

    instance = schema_tools.synthesize(schema)
    validator = Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    )
    assert list(validator.iter_errors(instance)) == []
