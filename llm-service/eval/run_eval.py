"""Measure how reliably the model returns schema-valid JSON.

The claim "the gateway reliably returns JSON" is a design claim until there
are numbers behind it. This runs saved pages through a live gateway and
reports them.

    python eval/run_eval.py --gateway http://localhost:8001 --out eval/REPORT.md

Needs a gateway in proxy mode, so it needs credentials and is not run in CI.

A caution about what this measures: schema conformance is FORMAT reliability,
not extraction correctness. A model can return a flawlessly valid record with
a hallucinated date. Where a page has a hand-written label in
eval/labels/<name>.json, field accuracy is reported too -- that is the number
that says whether extraction actually works.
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
EVENT_SCHEMA = HERE.parents[1] / "contracts" / "event.schema.json"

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
    args = parser.parse_args()

    pages = sorted(PAGES_DIR.glob("*.html"))
    if not pages:
        print(f"No pages in {PAGES_DIR}. Save real event listing pages there first.")
        print("Pick them with Franco -- he owns targets.json, and pages he will")
        print("not actually fetch would make these numbers meaningless.")
        return 1

    schema = build_array_schema(json.loads(EVENT_SCHEMA.read_text(encoding="utf-8")))
    headers = {"Content-Type": "application/json"}
    if args.gateway_key:
        headers["Authorization"] = f"Bearer {args.gateway_key}"

    results = []
    for page in pages:
        print(f"[eval] {page.name} ...", end=" ", flush=True)
        results.append(run_one(page, schema, args, headers))
        print(results[-1]["status"])

    report = render(results, args)
    Path(args.out).write_text(report, encoding="utf-8")
    print(f"\n[eval] wrote {args.out}")
    print(summarise(results))
    return 0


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
    events = json.loads(payload["choices"][0]["message"]["content"]).get("events", [])
    usage = payload.get("usage", {})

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
    """Compare extracted fields with a hand-written label, if one exists.

    Matching is by title, so a hallucinated or missed event shows up as a
    miss rather than quietly scoring well on the events that were found.
    """
    label_path = LABELS_DIR / f"{page.stem}.json"
    if not label_path.exists():
        return None

    expected = json.loads(label_path.read_text(encoding="utf-8"))
    by_title = {_normalise(e.get("title")): e for e in events}

    fields = ["title", "start_time", "location", "category"]
    hits = {f: 0 for f in fields}
    matched = 0

    for want in expected:
        got = by_title.get(_normalise(want.get("title")))
        if got is None:
            continue
        matched += 1
        for field in fields:
            if field not in want:
                continue
            if field == "start_time":
                if _same_instant(want[field], got.get(field)):
                    hits[field] += 1
            elif _normalise(want[field]) == _normalise(got.get(field)):
                hits[field] += 1

    return {
        "expected": len(expected),
        "found": len(events),
        "matched": matched,
        "field_hits": hits,
    }


# Curly quotes, dashes and non-breaking spaces vary between what a page renders
# and what a model emits. Counting those as extraction errors would measure
# typography rather than comprehension.
_PUNCT = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", " ": " ", "…": "...",
})


def _normalise(value):
    if isinstance(value, dict):
        value = value.get("name")
    if value is None:
        return None
    text = str(value).translate(_PUNCT).strip().lower()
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


def render(results: list[dict], args) -> str:
    total = len(results)
    first = sum(r["status"] == "valid_first_try" for r in results)
    after = sum(r["status"] == "valid_after_retry" for r in results)
    latencies = sorted(r["latency"] for r in results)

    lines = [
        "# llm-service evaluation",
        "",
        f"- Generated: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"- Gateway: `{args.gateway}`",
        f"- Model: `{args.model or 'gateway default'}`",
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
        "## Tokens",
        "",
        f"- Prompt: {sum(r.get('prompt_tokens', 0) for r in results):,}",
        f"- Completion: {sum(r.get('completion_tokens', 0) for r in results):,}",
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
    lines += ["", "## Field accuracy (hand-labelled pages)", ""]
    if not labelled:
        lines += [
            "No labelled pages. **Schema conformance above measures format",
            "reliability, not extraction correctness** -- a model can return a",
            "flawlessly valid record containing a hallucinated date. Add labels",
            "in `eval/labels/<page>.json` before quoting these numbers as",
            "evidence that extraction works.",
        ]
    else:
        lines += ["| Page | Expected | Found | Matched | Title | Start | Location | Category |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in labelled:
            a = r["accuracy"]
            h = a["field_hits"]
            lines.append(
                f"| {r['page']} | {a['expected']} | {a['found']} | {a['matched']} | "
                f"{h['title']} | {h['start_time']} | {h['location']} | {h['category']} |"
            )

    errors = [r for r in results if r.get("error")]
    if errors:
        lines += ["", "## Failures", ""]
        for r in errors:
            lines += [f"**{r['page']}**", "", "```", r["error"], "```", ""]

    return "\n".join(lines) + "\n"


def _pct(n: int, total: int) -> str:
    return f"{(100 * n / total):.0f}%" if total else "n/a"


def _p(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    return sorted_values[min(int(q * len(sorted_values)), len(sorted_values) - 1)]


if __name__ == "__main__":
    raise SystemExit(main())
