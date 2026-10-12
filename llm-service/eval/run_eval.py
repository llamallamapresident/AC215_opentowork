"""Measure how reliably the model returns schema-valid JSON.

The claim "the gateway reliably returns JSON" is a design claim until there
are numbers behind it. This runs saved pages through a live gateway and
reports them.

    python eval/run_eval.py --gateway http://localhost:8001 --out eval/REPORT.md

Needs a gateway in proxy mode, so it needs credentials and is not run in CI.

A caution about what this measures: schema conformance is FORMAT reliability,
not extraction correctness. A model can return a flawlessly valid record with
a hallucinated date. Where a page has a label in eval/labels/<name>.json,
field accuracy is reported too -- that is the number that says whether
extraction actually works. See eval/SOURCES.md for where each label came
from; they are not all equally strong evidence.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import time
from datetime import datetime
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
PAGES_DIR = HERE / "pages"
LABELS_DIR = HERE / "labels"
RAW_DIR = HERE / "raw"
EVENT_SCHEMA = HERE.parents[1] / "contracts" / "event.schema.json"

# gemini-3.5-flash-lite list price, USD per million tokens. Only used to put a
# figure in the report; override if the model changes.
PRICE_IN, PRICE_OUT = 0.30, 2.50
PRICE_IN_PER_M, PRICE_OUT_PER_M = f"${PRICE_IN}", f"${PRICE_OUT}"

# Scored fields. location_name and location_address are read out of the
# location object, which event.schema.json keeps separate.
FIELDS = ["title", "start_time", "end_time", "location_name", "location_address", "category"]

PROMPT = """Extract every event listed on this page.

Return JSON matching the provided schema exactly. Use ISO 8601 timestamps with
an explicit UTC offset. If a field is genuinely absent from the page, use null
rather than inventing a value.

Page source: {url}

{html}"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gateway", default="http://localhost:8001")
    parser.add_argument("--gateway-key", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", default=str(HERE / "REPORT.md"))
    parser.add_argument("--max-chars", type=int, default=400_000)
    parser.add_argument(
        "--rescore", action="store_true",
        help="Re-score the last run's saved output against the current labels, "
             "without calling the model. Use after correcting a label.")
    args = parser.parse_args()

    pages = sorted(PAGES_DIR.glob("*.html"))
    if not pages:
        print(f"No pages in {PAGES_DIR}. Save real event listing pages there first.")
        print("Pick them with Franco -- he owns targets.json, and pages he will")
        print("not actually fetch would make these numbers meaningless.")
        return 1

    if args.rescore:
        return rescore(args)

    schema = build_array_schema(json.loads(EVENT_SCHEMA.read_text(encoding="utf-8")))
    headers = {"Content-Type": "application/json"}
    if args.gateway_key:
        headers["Authorization"] = f"Bearer {args.gateway_key}"

    health = probe_gateway(args.gateway, headers)
    if health.get("mode") == "stub":
        print("\nREFUSING TO RUN: the gateway is in stub mode.")
        print("It would grade the stub's synthesiser, not a model, and score")
        print("perfectly while measuring nothing. Set UPSTREAM_BASE_URL and")
        print("UPSTREAM_API_KEY, restart llm-service, and try again.")
        return 2
    print(f"[eval] gateway mode={health.get('mode')} "
          f"model={health.get('chat_model')}\n")

    RAW_DIR.mkdir(exist_ok=True)
    results = []
    for page in pages:
        print(f"[eval] {page.name} ...", end=" ", flush=True)
        results.append(run_one(page, schema, args, headers))
        print(results[-1]["status"])

    # Saved alongside the raw answers so the report can be rebuilt after a
    # label correction without paying for another run. Labels get corrected
    # more often than models get re-measured.
    (RAW_DIR / "_run.json").write_text(
        json.dumps({"health": health, "results": results}, indent=2, default=str) + "\n",
        encoding="utf-8")

    report = render(results, args, health)
    Path(args.out).write_text(report, encoding="utf-8")
    print(f"\n[eval] wrote {args.out}")
    print(summarise(results))
    return 0


def rescore(args) -> int:
    """Rebuild the report from the last run's saved output."""
    run_path = RAW_DIR / "_run.json"
    if not run_path.exists():
        print(f"No saved run at {run_path}. Do a full run first.")
        return 1

    saved = json.loads(run_path.read_text(encoding="utf-8"))
    results = []
    for result in saved["results"]:
        raw_path = RAW_DIR / f"{Path(result['page']).stem}.json"
        if raw_path.exists():
            events = json.loads(raw_path.read_text(encoding="utf-8"))
            result = dict(result)
            result["accuracy"] = score_against_label(Path(result["page"]), events)
        results.append(result)

    report = render(results, args, saved.get("health", {}))
    Path(args.out).write_text(report, encoding="utf-8")
    print(f"[eval] re-scored from {RAW_DIR} (no model calls)")
    print(f"[eval] wrote {args.out}")
    print(summarise(results))
    return 0


def probe_gateway(gateway: str, headers: dict) -> dict:
    """Ask the gateway what it is, so the report records what was measured.

    A report that does not name the model it tested is not evidence of much,
    and six weeks later nobody can reconstruct it.
    """
    try:
        response = httpx.get(f"{gateway.rstrip('/')}/health", headers=headers, timeout=10)
        return response.json() if response.status_code == 200 else {}
    except httpx.RequestError as exc:
        print(f"\n[eval] could not reach {gateway}: {exc}")
        return {}


def build_array_schema(event_schema: dict) -> dict:
    """The extractor asks for many events per page, so wrap the contract."""
    return {
        "type": "object",
        "properties": {"events": {"type": "array", "items": event_schema}},
        "required": ["events"],
    }


def run_one(page: Path, schema: dict, args, headers: dict) -> dict:
    html = page.read_text(encoding="utf-8", errors="replace")[: args.max_chars]
    body = {
        "messages": [
            {"role": "user", "content": PROMPT.format(url=page.stem, html=html)}
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "EventList", "schema": schema},
        },
    }
    if args.model:
        body["model"] = args.model

    started = time.monotonic()
    try:
        response = httpx.post(
            f"{args.gateway.rstrip('/')}/v1/chat/completions",
            json=body,
            headers=headers,
            timeout=180,
        )
    except httpx.RequestError as exc:
        return {"page": page.name, "status": "unreachable", "error": str(exc),
                "latency": time.monotonic() - started, "retries": 0, "events": 0}

    latency = time.monotonic() - started
    retries = int(response.headers.get("X-Yardbird-Retries", 0))

    if response.status_code != 200:
        return {"page": page.name, "status": "invalid", "retries": retries,
                "latency": latency, "events": 0,
                "error": json.dumps(response.json())[:400]}

    payload = response.json()
    content = payload["choices"][0]["message"]["content"]
    events = json.loads(content).get("events", [])
    usage = payload.get("usage", {})

    # Keep the model's own answer. Without it a mismatch cannot be attributed
    # to the model or to the label without paying for another run.
    (RAW_DIR / f"{page.stem}.json").write_text(
        json.dumps(events, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "page": page.name,
        "status": "valid_first_try" if retries == 0 else "valid_after_retry",
        "retries": retries,
        "latency": latency,
        "events": len(events),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "accuracy": score_against_label(page, events),
    }


def score_against_label(page: Path, events: list) -> dict | None:
    """Compare extracted fields with a label, if one exists.

    Matching is by title, so a hallucinated or missed event shows up as a
    miss rather than quietly scoring well on the events that were found.
    """
    label_path = LABELS_DIR / f"{page.stem}.json"
    if not label_path.exists():
        return None

    expected = json.loads(label_path.read_text(encoding="utf-8"))
    by_title = {_normalise(e.get("title")): e for e in events}

    hits = {f: 0 for f in FIELDS}
    # Counted separately from hits: a field absent from the labels was never
    # checked, which is not the same as the model getting it wrong. Reporting
    # the two as one number would read as a failure that did not happen.
    checked = {f: 0 for f in FIELDS}
    mismatches = []
    missed_titles = []
    matched = 0

    for want in expected:
        got = by_title.get(_normalise(want.get("title")))
        if got is None:
            missed_titles.append(want.get("title"))
            continue
        matched += 1
        for field in FIELDS:
            want_value = _field(want, field)
            if want_value is None:
                continue
            got_value = _field(got, field)
            checked[field] += 1
            if field in ("start_time", "end_time"):
                ok = _same_instant(want_value, got_value)
            else:
                ok = _normalise(want_value) == _normalise(got_value)
            if ok:
                hits[field] += 1
            else:
                mismatches.append({
                    "title": want.get("title"),
                    "field": field,
                    "expected": want_value,
                    "got": got_value,
                })

    return {
        "expected": len(expected),
        "found": len(events),
        "matched": matched,
        "field_hits": hits,
        "field_checked": checked,
        "mismatches": mismatches,
        "missed_titles": missed_titles,
    }


# Curly quotes, dashes and non-breaking spaces vary between what a page renders
# and what a model emits. Counting those as extraction errors would measure
# typography rather than comprehension.
_PUNCT = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", " ": " ", "…": "...",
})


# Invisible characters that appear in real page markup -- the SEAS feed
# prefixes one title with seven zero-width spaces. A model that strips them is
# behaving correctly, so they must not count as a mismatch.
_INVISIBLE = re.compile(r"[​‌‍‎‏﻿­]")


def _normalise(value):
    if isinstance(value, dict):
        value = value.get("name")
    if value is None:
        return None
    text = _INVISIBLE.sub("", str(value)).translate(_PUNCT).strip().lower()
    return re.sub(r"\s+", " ", text)


def _same_instant(want, got) -> bool:
    """Compare timestamps as instants, not strings.

    The same moment can be written several ways -- a Z suffix instead of an
    offset, seconds present or absent. Only a genuine disagreement about when
    the event starts should count against the model.
    """
    if want is None or got is None:
        return want == got
    try:
        a = datetime.fromisoformat(str(want).replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(got).replace("Z", "+00:00"))
    except ValueError:
        return _normalise(want) == _normalise(got)
    if (a.tzinfo is None) != (b.tzinfo is None):
        return a.replace(tzinfo=None) == b.replace(tzinfo=None)
    return a == b


def summarise(results: list[dict]) -> str:
    total = len(results)
    first = sum(r["status"] == "valid_first_try" for r in results)
    after = sum(r["status"] == "valid_after_retry" for r in results)
    return (
        f"valid first try: {first}/{total}   "
        f"valid after retry: {first + after}/{total}   "
        f"failed: {total - first - after}/{total}"
    )


def render(results: list[dict], args, health: dict) -> str:
    total = len(results)
    first = sum(r["status"] == "valid_first_try" for r in results)
    after = sum(r["status"] == "valid_after_retry" for r in results)
    latencies = sorted(r["latency"] for r in results)
    prompt_tokens = sum(r.get("prompt_tokens", 0) for r in results)
    completion_tokens = sum(r.get("completion_tokens", 0) for r in results)

    lines = [
        "# llm-service evaluation",
        "",
        f"- Generated: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"- Gateway: `{args.gateway}` (mode: {health.get('mode', 'unknown')})",
        f"- Model: `{args.model or health.get('chat_model') or 'unknown'}`",
        f"- Pages: {total}",
        "",
        "## Schema conformance",
        "",
        f"- Valid on first try: **{first}/{total}** ({_pct(first, total)})",
        f"- Valid within one retry: **{first + after}/{total}** ({_pct(first + after, total)})",
        f"- Failed after retry: {total - first - after}/{total}",
        "",
        "## Latency",
        "",
        f"- p50: {_p(latencies, 0.5):.1f}s",
        f"- p95: {_p(latencies, 0.95):.1f}s",
        f"- mean: {statistics.mean(latencies):.1f}s" if latencies else "- mean: n/a",
        "",
        "## Tokens and cost",
        "",
        f"- Prompt: {prompt_tokens:,}",
        f"- Completion: {completion_tokens:,}",
        f"- Estimated cost: **${_cost(prompt_tokens, completion_tokens):.3f}** "
        f"for {total} page{'s' if total != 1 else ''} "
        f"(${_cost(prompt_tokens, completion_tokens) / max(total, 1):.4f}/page) "
        f"at {PRICE_IN_PER_M}/1M in, {PRICE_OUT_PER_M}/1M out",
        "",
        "## Per page",
        "",
        "| Page | Status | Retries | Latency | Events |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r['page']} | {r['status']} | {r['retries']} | "
            f"{r['latency']:.1f}s | {r['events']} |"
        )

    labelled = [r for r in results if r.get("accuracy")]
    lines += ["", "## Field accuracy (labelled pages)", ""]
    if not labelled:
        lines += [
            "No labelled pages. **Schema conformance above measures format",
            "reliability, not extraction correctness** -- a model can return a",
            "flawlessly valid record containing a hallucinated date. Add labels",
            "in `eval/labels/<page>.json` before quoting these numbers as",
            "evidence that extraction works.",
        ]
    else:
        lines += [
            "Each cell is hits/checked. A dash means the labels carry no value for",
            "that field, so it was never checked -- which is not the same as the",
            "model getting it wrong.",
            "",
            "| Page | Labelled | Found | Matched | Title | Start | End | Venue | Address | Category |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in labelled:
            a = r["accuracy"]
            cells = " | ".join(
                _ratio(a["field_hits"][f], a["field_checked"][f])
                for f in FIELDS
            )
            lines.append(
                f"| {r['page']} | {a['expected']} | {a['found']} | {a['matched']} | {cells} |"
            )

        all_mismatches = [
            (r["page"], m) for r in labelled for m in r["accuracy"]["mismatches"]
        ]
        all_missed = [
            (r["page"], t) for r in labelled for t in r["accuracy"]["missed_titles"]
        ]

        if all_missed:
            lines += ["", "### Events in the labels that the model did not return", ""]
            lines += [f"- `{page}` — {title}" for page, title in all_missed]

        if all_mismatches:
            lines += [
                "",
                "### Field mismatches",
                "",
                "Worth reading individually rather than counting. Some are model",
                "errors; others are labelling judgement calls, and the raw model",
                "output in `eval/raw/` shows exactly what was returned.",
                "",
                "| Page | Event | Field | Label | Model |",
                "|---|---|---|---|---|",
            ]
            for page, m in all_mismatches:
                title = str(m["title"])[:48]
                lines.append(
                    f"| {page} | {title} | {m['field']} | "
                    f"{_cell(m['expected'])} | {_cell(m['got'])} |"
                )
        elif not all_missed:
            lines += ["", "No mismatches on any checked field.", ""]

    errors = [r for r in results if r.get("error")]
    if errors:
        lines += ["", "## Failures", ""]
        for r in errors:
            lines += [f"**{r['page']}**", "", "```", r["error"], "```", ""]

    return "\n".join(lines) + "\n"


def _field(record: dict, field: str):
    """Pull a comparable value, flattening `location` the way the schema does.

    event.schema.json splits a venue into location.name and location.address.
    A label that writes "MCS (54 Dunster Street)" as one string would mark a
    model wrong for correctly separating them -- which is exactly what
    happened on the first run of this evaluation.
    """
    if field in ("location_name", "location_address"):
        value = record.get("location")
        part = field.split("_", 1)[1]
        if isinstance(value, dict):
            return value.get(part)
        # A bare string label is taken as the venue name.
        return value if part == "name" else None
    return record.get(field)


def _ratio(hits: int, checked: int) -> str:
    return f"{hits}/{checked}" if checked else "—"


def _cell(value) -> str:
    if value is None:
        return "_null_"
    if isinstance(value, dict):
        value = value.get("name")
    return str(value).replace("|", "\\|")[:60]


def _cost(prompt_tokens: int, completion_tokens: int) -> float:
    return prompt_tokens / 1e6 * PRICE_IN + completion_tokens / 1e6 * PRICE_OUT


def _pct(n: int, total: int) -> str:
    return f"{(100 * n / total):.0f}%" if total else "n/a"


def _p(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    return sorted_values[min(int(q * len(sorted_values)), len(sorted_values) - 1)]


if __name__ == "__main__":
    raise SystemExit(main())
