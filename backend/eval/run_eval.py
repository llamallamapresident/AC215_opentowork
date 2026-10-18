"""Measure the classifier on the labelled fixtures: primary-category accuracy and subcategory hits.

    python eval/run_eval.py --gateway http://localhost:8001 --out eval/REPORT.md

Needs llm-service in proxy mode. With a real key the numbers mean something;
with extractor/dev/fake_gemini.py behind the gateway they only prove the
plumbing, and the report says which it was.

No database. The prompt, the response schema, and the interpretation are the
app's own functions (app/enrich.py), driven from contracts/fixtures/events.json
and scored against eval/labels.json. Keyword aliases and bans are not applied
(they live in the database), so keyword counts here are an upper bound.

Until this has been run with the real model, "the classifier works" is a
design claim, not a result. Commit REPORT.md when it has.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
CONTRACTS = BACKEND.parent / "contracts"

# gemini-3.5-flash-lite list price, USD per million tokens, for a figure in the report.
PRICE_IN, PRICE_OUT = 0.30, 2.50


def fixture_rows() -> list[dict]:
    events = json.loads((CONTRACTS / "fixtures" / "events.json").read_text(encoding="utf-8"))
    return [
        {
            "id": i + 1,
            "source_id": e["source_id"],
            "title": e["title"],
            "description": e.get("description"),
            "location_name": (e.get("location") or {}).get("name"),
            "start_time": datetime.fromisoformat(e["start_time"]),
            "tags": e.get("tags") or [],
        }
        for i, e in enumerate(events)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gateway", default="http://localhost:8001", help="llm-service root (no /v1)")
    parser.add_argument("--gateway-key", default=os.environ.get("LLM_API_KEY", ""))
    parser.add_argument("--out", default=str(HERE / "REPORT.md"))
    args = parser.parse_args()

    # app.llm reads its settings at import, so set them first.
    os.environ["LLM_BASE_URL"] = args.gateway.rstrip("/") + "/v1"
    os.environ["LLM_API_KEY"] = args.gateway_key
    sys.path.insert(0, str(BACKEND))
    import httpx  # noqa: E402

    from app import enrich, llm, taxonomy  # noqa: E402

    labels = {k: v for k, v in json.loads((HERE / "labels.json").read_text(encoding="utf-8")).items()
              if not k.startswith("$")}
    vocab = taxonomy.flatten(taxonomy.load())
    known = {r["slug"]: r for r in vocab}
    rows = fixture_rows()
    schema = enrich.response_schema(vocab)

    with httpx.Client() as client:
        mode = llm.gateway_mode(client)
        if mode != "proxy":
            print(f"gateway at {args.gateway} reports mode={mode!r}; need proxy mode (a key, or the fake Gemini)")
            return 1
        health = client.get(f"{args.gateway.rstrip('/')}/health").json()
        results: dict[int, enrich.Decision] = {}
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        calls = failures = retries = 0
        started = time.time()
        for start in range(0, len(rows), enrich.BATCH_SIZE):
            batch = rows[start:start + enrich.BATCH_SIZE]
            messages = enrich.build_messages(vocab, batch, [])
            try:
                parsed, use, model, retried = llm.chat_json(client, messages, schema_name="EventClassification",
                                                            schema=schema)
            except llm.LLMError as exc:
                failures += 1
                print(f"batch starting at id {batch[0]['id']} failed: {exc}")
                continue
            calls += 1
            retries += retried
            for key in usage:
                usage[key] += int(use.get(key) or 0)
            for item in parsed.get("results") or []:
                if isinstance(item, dict) and isinstance(item.get("id"), int):
                    results[item["id"]] = enrich.interpret(item, known, resolve=lambda s: {x: x for x in s})
        elapsed = time.time() - started

    # Score.
    lines = []
    strict = lenient = sub_hits = labelled = answered = 0
    keyword_counts: list[int] = []
    dropped_total = 0
    for row in rows:
        label = labels.get(row["title"])
        decision = results.get(row["id"])
        if decision is None:
            lines.append(f"| {row['title']} | {label['primary'][0] if label else ''} | *no answer* | | |")
            continue
        answered += 1
        keyword_counts.append(len(decision.keywords))
        dropped_total += len(decision.dropped)
        if label is None:
            lines.append(f"| {row['title']} | (unlabelled) | {decision.primary} | {', '.join(decision.subcategories)} | |")
            continue
        labelled += 1
        s = decision.primary == label["primary"][0]
        le = decision.primary in label["primary"] or (decision.secondary in label["primary"] and s is False and False)
        le = decision.primary in label["primary"]
        hit = bool(set(decision.subcategories) & set(label["subcategories_any"]))
        strict += s
        lenient += le
        sub_hits += hit
        mark = "yes" if s else ("lenient" if le else "NO")
        lines.append(f"| {row['title']} | {label['primary'][0]} | {decision.primary}"
                     f"{' + ' + decision.secondary if decision.secondary else ''} | "
                     f"{', '.join(decision.subcategories)} {'(hit)' if hit else '(miss)'} | {mark} |")

    cost = usage["prompt_tokens"] / 1e6 * PRICE_IN + usage["completion_tokens"] / 1e6 * PRICE_OUT
    fake = "fake" in str(health.get("chat_model", "")).lower() or model_is_fake(health)
    report = f"""# Classifier evaluation

Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} by `backend/eval/run_eval.py`
against `{args.gateway}` (chat model: `{health.get('chat_model')}`).

{'**These numbers come from the fake Gemini and say nothing about quality; they prove the plumbing.**' if fake else ''}

| Metric | Value |
|---|---|
| Events | {len(rows)} ({labelled} labelled, {answered} answered) |
| Primary category, strict (best label) | {strict}/{labelled} = {pct(strict, labelled)} |
| Primary category, lenient (any acceptable label) | {lenient}/{labelled} = {pct(lenient, labelled)} |
| At least one expected subcategory | {sub_hits}/{labelled} = {pct(sub_hits, labelled)} |
| Keywords per event (mean) | {sum(keyword_counts) / len(keyword_counts):.1f} |
| Answers the code refused (invalid slugs, blocked keywords) | {dropped_total} |
| Model calls / failed batches / gateway retries | {calls} / {failures} / {retries} |
| Tokens in / out | {usage['prompt_tokens']} / {usage['completion_tokens']} |
| Cost at list price | ${cost:.4f} |
| Wall time | {elapsed:.1f}s |

| Event | Expected | Got | Subcategories | Primary ok |
|---|---|---|---|---|
""" + "\n".join(lines) + "\n"
    Path(args.out).write_text(report, encoding="utf-8")
    print(report)
    return 0 if calls else 1


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "n/a"


def model_is_fake(health: dict) -> bool:
    # The fake Gemini is reached through a gateway whose UPSTREAM_BASE_URL points at
    # localhost; the gateway does not expose that, so the caller says so by env.
    return os.environ.get("EVAL_FAKE_UPSTREAM", "").lower() in {"1", "true", "yes"}


if __name__ == "__main__":
    sys.exit(main())
