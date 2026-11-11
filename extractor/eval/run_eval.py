"""Compare extraction prompts on saved pages, through the extractor's own code path.

    python eval/run_eval.py --prompt v1 --prompt v2 --repeat 3   # all pages in pages.json
    python eval/run_eval.py --prompt v2 --pages tricky,hks       # some of them

Each page goes through what a run does: parsers/llm.prepare (the cleaned text),
parsers/llm.extract (one model call through llm-service, with the prompt version
named), then validate.Checker, the same acceptance rules as a run. llm-service/eval
measures the gateway (raw HTML, its own prompt); this measures the extractor.

The model is not deterministic, so --repeat runs each prompt on each page several
times and the report adds them up: a difference that shows in one run out of three
is noise until it shows in all three.

Scored at two stages, against labels:
    model      the model's answer as returned
    posted     what validation accepts: what would reach the database

    recall       labelled events found (titles compared case-, space- and
                 punctuation-blind; a label stuck to the front, "Lecture Series -
                 Title", still matches and is listed as a title note)
    start, end   of those, how many have the labelled local start / end; a
                 date-only label must come back date-only (all-day), never 00:00 or 23:59
    extra        events not in the labels, only where labels list the whole page
    duplicates   the same title and start twice
    absent       must-not-extract items (closures, deadlines, an injected
                 instruction) that came back

A page in pages.json may set "not_events": labelled titles the extractor rejects on
purpose (a deadline in llm-service's labels), each with a reason. They are scored
as must-not-extract instead, and the report lists them.

Writes eval/REPORT.md, and every model answer to eval/raw/<prompt>/<page>.<run>.json.
Needs llm-service with a real model (UPSTREAM_*) at LLM_BASE_URL, except with
--from-raw, which scores the answers saved by an earlier run again (after a change
to validation or to the labels) without calling the model.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import httpx  # noqa: E402

import config  # noqa: E402
from parsers import llm  # noqa: E402
from validate import Checker  # noqa: E402

TZ = ZoneInfo(config.DEFAULT_TIMEZONE)
STAGES = ("model", "posted")


def norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def local(value: str | None) -> str | None:
    """'2026-10-07T16:30:00-04:00' -> '2026-10-07T16:30'; '2026-10-12' stays a date."""
    if not value:
        return None
    return value[:16] if "T" in value else value[:10]


def load_labels(path: Path, not_events: dict | None = None) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):   # llm-service/eval: the whole of page 1, transcribed
        data = {"events": [{"title": e["title"], "start": local(e.get("start_time")),
                            "end": local(e.get("end_time"))} for e in data],
                "absent": [], "complete": True}
    for title in not_events or {}:
        data["events"] = [e for e in data["events"] if e["title"] != title]
        data["absent"] = data.get("absent", []) + [title]
    return data


def from_model(c: llm.Candidate) -> tuple:
    return norm(c.title), local(c.start), local(c.end), c.title


def from_record(r: dict) -> tuple:
    """A posted record, its times back in local wall-clock form; all-day ones as dates."""
    def wall(value, all_day, is_end=False):
        if not value:
            return None
        t = datetime.fromisoformat(value).astimezone(TZ)
        if all_day:
            if is_end and t.hour == 0 and t.minute == 0:   # exclusive midnight end
                t = t.fromordinal(t.toordinal() - 1)
            return t.strftime("%Y-%m-%d")
        return t.strftime("%Y-%m-%dT%H:%M")
    all_day = "all-day" in (r.get("tags") or [])
    return norm(r["title"]), wall(r["start_time"], all_day), wall(r.get("end_time"), all_day, True), r["title"]


def same_title(label: str, got: str) -> bool:
    return label == got or (len(label) > 12 and (got.endswith(label) or label.endswith(got)))


def score(got: list[tuple], labels: dict) -> dict:
    want = labels["events"]
    s = {"found": len(got), "labelled": len(want), "matched": 0, "start_ok": 0, "end_ok": 0,
         "end_checked": 0, "misses": [], "wrong": [], "title_notes": []}
    used: set[int] = set()
    for w in want:
        lt = norm(w["title"])
        candidates = [i for i, g in enumerate(got) if i not in used and same_title(lt, g[0])]
        i = next((i for i in candidates if g_start(got[i]) == w["start"]), None)
        i = i if i is not None else next((i for i in candidates if (g_start(got[i]) or "")[:10] ==
                                          (w["start"] or "")[:10]), None)
        i = i if i is not None else (candidates[0] if candidates else None)
        if i is None:
            s["misses"].append(w["title"])
            continue
        used.add(i)
        g = got[i]
        s["matched"] += 1
        if g[0] != lt:
            s["title_notes"].append(f"{w['title']!r} came back as {g[3]!r}")
        if g[1] == w["start"]:
            s["start_ok"] += 1
        else:
            s["wrong"].append((w["title"], "start", w["start"], g[1]))
        if "end" in w:
            s["end_checked"] += 1
            if g[2] == w["end"]:
                s["end_ok"] += 1
            else:
                s["wrong"].append((w["title"], "end", w["end"], g[2]))
    labelled = [norm(w["title"]) for w in want]
    s["extra"] = [g[3] for i, g in enumerate(got) if i not in used
                  and not any(same_title(lt, g[0]) for lt in labelled)] if labels.get("complete") else []
    seen, s["duplicates"] = set(), []
    for g in got:
        if (g[0], g[1]) in seen:
            s["duplicates"].append(g[3])
        seen.add((g[0], g[1]))
    s["absent"] = [a for a in labels.get("absent", []) if any(norm(a) in g[0] for g in got)]
    return s


def g_start(g: tuple) -> str | None:
    return g[1]


def run(args) -> int:
    manifest = json.loads((HERE / "pages.json").read_text(encoding="utf-8"))["pages"]
    if args.pages:
        wanted = set(args.pages.split(","))
        manifest = [p for p in manifest if p["name"] in wanted]
    schema = json.loads(config.EVENT_SCHEMA_FILE.read_text(encoding="utf-8"))
    client = httpx.Client(headers={"User-Agent": config.USER_AGENT}, timeout=180)
    mode = "saved answers (--from-raw)" if args.from_raw else llm.gateway_mode(client)
    if mode != "proxy" and not args.from_raw:
        print(f"llm-service at {config.LLM_BASE_URL} is in {mode!r} mode; the eval needs the real model")
        return 1
    rows = []
    for run_no in range(1, args.repeat + 1):
        for version in args.prompt:
            for p in manifest:
                rows.append(one(p, version, run_no, schema, client, args.from_raw))
    out = Path(args.out)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(report(rows, mode, args, manifest))
    print(f"report: {out}")
    return 0


def one(p: dict, version: str, run_no: int, schema: dict, client: httpx.Client,
        from_raw: bool = False) -> dict:
    html = (HERE / p["html"]).read_text(encoding="utf-8")
    page = llm.prepare(html, p["url"])
    today = datetime.fromisoformat(p["today"]).replace(hour=9, tzinfo=TZ)
    raw = HERE / "raw" / version / f"{p['name']}.{run_no}.json"
    started = time.monotonic()
    if from_raw:
        if not raw.exists():
            return {"prompt": version, "page": p["name"], "run": run_no, "error": f"no saved answer {raw}"}
        candidates = [llm.Candidate(**c) for c in json.loads(raw.read_text(encoding="utf-8"))]
    else:
        try:
            candidates = llm.extract(page, timezone=config.DEFAULT_TIMEZONE, today=today,
                                     event_schema=schema, client=client, prompt=version).candidates
        except llm.LLMError as exc:
            print(f"run {run_no} {version} {p['name']}: failed: {exc}", flush=True)
            return {"prompt": version, "page": p["name"], "run": run_no, "error": str(exc)}
        raw.parent.mkdir(parents=True, exist_ok=True)
        with open(raw, "w", encoding="utf-8", newline="\n") as f:
            json.dump([c.__dict__ for c in candidates], f, indent=1, ensure_ascii=False)
    seconds = time.monotonic() - started

    labels = load_labels(HERE / p["labels"], p.get("not_events"))
    checker = Checker(schema, today)
    posted, rejected = [], []
    for c in candidates:
        verdict = checker.check(llm.Candidate(**{**c.__dict__, "warnings": list(c.warnings)}),
                                source_id=p["name"], listing_url=p["url"], tz=TZ, default_category=None,
                                extracted_at=today.isoformat(timespec="seconds"), page=page)
        if verdict.accepted:
            posted.append(from_record(verdict.record))
        else:
            rejected.append(f"{c.title}: {verdict.reasons[0]}")
    row = {"prompt": version, "page": p["name"], "run": run_no, "seconds": round(seconds, 1),
           "model": score([from_model(c) for c in candidates], labels),
           "posted": score(posted, labels), "rejected": rejected}
    m, q = row["model"], row["posted"]
    print(f"run {run_no} {version} {p['name']:20} model: {m['matched']}/{m['labelled']} found, "
          f"{len(m['absent'])} must-not  | posted: {q['matched']}/{q['labelled']}, start {q['start_ok']}, "
          f"end {q['end_ok']}/{q['end_checked']}, extra {len(q['extra'])}, must-not {len(q['absent'])}",
          flush=True)
    return row


def report(rows: list[dict], mode: str, args, manifest: list[dict]) -> str:
    ok = [r for r in rows if "error" not in r]
    versions = list(dict.fromkeys(r["prompt"] for r in rows))
    lines = ["# Extraction prompt evaluation", "",
             f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
             f"- Gateway: `{config.LLM_BASE_URL}` (mode: {mode}); "
             f"runs per prompt and page: {args.repeat}",
             "- Path: `parsers/llm.prepare` → `parsers/llm.extract` → `validate.Checker`, as in a run",
             f"- Failed calls: {len(rows) - len(ok)}", ""]
    notes = [(p["name"], t, why) for p in manifest for t, why in (p.get("not_events") or {}).items()]
    if notes:
        lines += ["Labels scored as must-not-extract, because the extractor rejects them on purpose:", ""]
        lines += [f"- {name}: {t!r}. {why}" for name, t, why in notes] + [""]
    for stage in STAGES:
        lines += [f"## Totals, {stage}" + (" (the model's answer)" if stage == "model"
                                             else " (after validation: what reaches the database)"), "",
                  "| Prompt | Recall | Start right | End right | Extra (complete pages) | Duplicates "
                  "| Must-not-extract that came back |",
                  "|---|---|---|---|---|---|---|"]
        for v in versions:
            rs = [r[stage] for r in ok if r["prompt"] == v]
            t = lambda k: sum(r[k] for r in rs)  # noqa: E731
            n = lambda k: sum(len(r[k]) for r in rs)  # noqa: E731
            lines.append(f"| {v} | {t('matched')}/{t('labelled')} | {t('start_ok')}/{t('matched')} | "
                         f"{t('end_ok')}/{t('end_checked')} | {n('extra')} | {n('duplicates')} | {n('absent')} |")
        lines.append("")
    lines += ["## Per page (posted, summed over runs)", "",
              "| Prompt | Page | Recall | Start | End | Extra | Must-not | Mean seconds |",
              "|---|---|---|---|---|---|---|---|"]
    for v in versions:
        for page in dict.fromkeys(r["page"] for r in ok):
            rs = [r for r in ok if r["prompt"] == v and r["page"] == page]
            if not rs:
                continue
            q = [r["posted"] for r in rs]
            t = lambda k: sum(r[k] for r in q)  # noqa: E731
            lines.append(f"| {v} | {page} | {t('matched')}/{t('labelled')} | {t('start_ok')}/{t('matched')} | "
                         f"{t('end_ok')}/{t('end_checked')} | {sum(len(r['extra']) for r in q)} | "
                         f"{sum(len(r['absent']) for r in q)} | "
                         f"{sum(r['seconds'] for r in rs) / len(rs):.1f} |")
    lines += ["", "## Item by item (posted)", "",
              "Each line says in how many runs it happened.", ""]
    for v in versions:
        for page in dict.fromkeys(r["page"] for r in ok):
            rs = [r for r in ok if r["prompt"] == v and r["page"] == page]
            counts: dict[str, int] = {}
            for r in rs:
                q = r["posted"]
                items = ([f"missed: {m}" for m in q["misses"]]
                         + [f"{f} of {title!r}: label {want}, got {got}" for title, f, want, got in q["wrong"]]
                         + [f"extra: {e}" for e in q["extra"]] + [f"duplicate: {d}" for d in q["duplicates"]]
                         + [f"must not extract, but did: {a}" for a in q["absent"]]
                         + [f"title: {n}" for n in q["title_notes"]])
                for item in dict.fromkeys(items):
                    counts[item] = counts.get(item, 0) + 1
            if counts:
                lines.append(f"**{v} · {page}**")
                lines += [f"- {item} ({k}/{len(rs)})" for item, k in counts.items()] + [""]
    lines.append("Raw answers: `eval/raw/<prompt>/<page>.<run>.json`.")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--prompt", action="append", choices=sorted(llm.PROMPTS), required=True)
    parser.add_argument("--pages", help="comma-separated page names from pages.json (default: all)")
    parser.add_argument("--repeat", type=int, default=1, help="runs per prompt and page (default 1)")
    parser.add_argument("--out", default=str(HERE / "REPORT.md"))
    parser.add_argument("--from-raw", action="store_true",
                        help="score the answers saved in eval/raw again, without calling the model")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
