"""JSON Schema helpers for the gateway.

Both functions are deliberately generic. The gateway has no knowledge of
contracts/event.schema.json or of any other particular schema: it works with
whatever schema arrives in the request, and the tests assert that by passing
schemas that have nothing to do with events.

sanitize_for_gemini
    Rewrite a JSON Schema into the subset Gemini's `responseSchema` accepts,
    and report everything it had to drop. The caller logs the drops, because
    each one is a constraint the model is no longer being asked to honour.

synthesize
    Build a minimal valid instance of a schema. Stub mode uses this so that a
    `docker compose up` with no API key still returns realistic, schema-valid
    records instead of a canned string.
"""
from __future__ import annotations

from datetime import datetime, timezone

# Keywords Gemini's responseSchema understands. Anything else is dropped.
#
# `additionalProperties` is deliberately absent: Gemini rejects the whole
# request with "Unknown name "additionalProperties" ... Cannot find field".
# Dropping it means the model is free to invent extra properties, but the
# original schema still forbids them and the response is validated against
# that, so an invented field triggers the corrective retry rather than
# reaching the caller.
_SUPPORTED = {
    "type", "description", "enum", "properties", "required", "items",
    "anyOf", "minimum", "maximum", "minItems", "maxItems", "nullable",
    "propertyOrdering",
}

# Gemini only accepts a `format` on strings, and only these two values.
_SUPPORTED_STRING_FORMATS = {"date-time", "enum"}

# Dropping these loses a real constraint, so they are worth logging.
# $schema/$id/title are bookkeeping and are dropped silently.
_SILENT_DROPS = {"$schema", "$id", "title", "$comment", "default", "examples"}


def sanitize_for_gemini(schema: dict) -> tuple[dict, list[str]]:
    """Return (schema Gemini will accept, list of dropped constraints).

    Dropped constraints are reported as "path: keyword=value" strings. They
    matter because the model is no longer asked to honour them, which is
    exactly why responses are validated against the *original* schema rather
    than this one.
    """
    dropped: list[str] = []
    return _sanitize(schema, "$", dropped), dropped


def _sanitize(node, path: str, dropped: list[str]):
    if not isinstance(node, dict):
        return node

    out: dict = {}
    nullable = False

    for key, value in node.items():
        if key in _SILENT_DROPS:
            continue

        if key == "type":
            # JSON Schema writes optional fields as ["string", "null"];
            # Gemini expresses the same thing as nullable + a single type.
            if isinstance(value, list):
                non_null = [t for t in value if t != "null"]
                if "null" in value:
                    nullable = True
                if len(non_null) == 1:
                    out["type"] = non_null[0]
                elif non_null:
                    out["anyOf"] = [{"type": t} for t in non_null]
            else:
                out["type"] = value

        elif key == "format":
            if value in _SUPPORTED_STRING_FORMATS:
                out["format"] = value
            else:
                # e.g. format: "uri" — Gemini rejects it, but the original
                # schema still enforces it when we validate the response.
                dropped.append(f"{path}: format={value}")

        elif key == "properties":
            out["properties"] = {
                name: _sanitize(sub, f"{path}.{name}", dropped)
                for name, sub in value.items()
            }

        elif key == "items":
            out["items"] = _sanitize(value, f"{path}[]", dropped)

        elif key == "anyOf":
            out["anyOf"] = [
                _sanitize(sub, f"{path}|{i}", dropped) for i, sub in enumerate(value)
            ]

        elif key in _SUPPORTED:
            out[key] = value

        else:
            dropped.append(f"{path}: {key}={value!r}")

    if nullable:
        out["nullable"] = True
    return out


def synthesize(schema: dict, *, _depth: int = 0):
    """Build a minimal instance satisfying `schema`, for stub mode.

    Objects get every declared property, not just the required ones, so a
    caller developing against stub mode sees a fully populated record.
    """
    if not isinstance(schema, dict):
        return None

    if "enum" in schema and schema["enum"]:
        return schema["enum"][0]

    if "anyOf" in schema and schema["anyOf"]:
        return synthesize(schema["anyOf"][0], _depth=_depth + 1)

    kind = _first_type(schema.get("type"))

    if kind == "object" or (kind is None and "properties" in schema):
        props = schema.get("properties") or {}
        if not props:
            return {}
        return {
            name: synthesize(sub, _depth=_depth + 1) for name, sub in props.items()
        }

    if kind == "array":
        if _depth > 8:  # guard against a self-referential schema
            return []
        return [synthesize(schema.get("items") or {}, _depth=_depth + 1)]

    if kind == "string":
        return _string_for(schema)

    if kind in ("number", "integer"):
        low = schema.get("minimum", 0)
        high = schema.get("maximum", low + 1)
        # Prefer 0 when it is in range: a latitude stub of -90 is technically
        # valid but reads as real data to anyone skimming stub output.
        value = 0 if low <= 0 <= high else (low + high) / 2
        return int(value) if kind == "integer" else float(value)

    if kind == "boolean":
        return True

    if kind == "null":
        return None

    return "stub"


def _first_type(declared):
    """A type may be a string, or a list like ["string", "null"]."""
    if isinstance(declared, list):
        non_null = [t for t in declared if t != "null"]
        return non_null[0] if non_null else "null"
    return declared


def _string_for(schema: dict) -> str:
    fmt = schema.get("format")
    if fmt == "date-time":
        return datetime.now(timezone.utc).isoformat(timespec="seconds")
    if fmt == "date":
        return datetime.now(timezone.utc).date().isoformat()
    if fmt == "uri":
        return "https://example.com/stub"
    if fmt == "email":
        return "stub@example.com"

    # Length bounds have to be honoured here even though the sanitizer drops
    # them for the upstream copy: stub mode synthesises against the caller's
    # original schema, and a stub record that fails the caller's own
    # validation would be worse than useless.
    value = "stub"
    low = schema.get("minLength")
    if isinstance(low, int) and len(value) < low:
        value += "x" * (low - len(value))
    high = schema.get("maxLength")
    if isinstance(high, int) and len(value) > high:
        value = value[:high]
    return value
