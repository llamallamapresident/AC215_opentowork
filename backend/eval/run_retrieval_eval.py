"""Compare /ask's retrieval modes (vector, fts, hybrid) on labelled questions.

    python eval/run_retrieval_eval.py                         retrieval only: no chat calls
    python eval/run_retrieval_eval.py --answer                also generate each answer and score its citations
    python eval/run_retrieval_eval.py --out eval/RETRIEVAL_REPORT.md

Runs against the live database and index (DATABASE_URL, LLM_BASE_URL), through
app/rag.py's own retrieval and answer functions, so it measures what /ask does.
Needs llm-service in proxy mode for vector and hybrid (one embedding per
question) and for --answer. In compose, with the backend code mounted:

    docker compose run --rm --no-deps -v ./backend/app:/app/backend/app \\
        -v ./backend/eval:/app/backend/eval embedder python eval/run_retrieval_eval.py --answer

Questions and labels: eval/retrieval_questions.json. A target is matched by
title prefix among upcoming, visible events, so labels survive re-scrapes;
targets whose events have passed are skipped and listed.

What the numbers mean:
    recall@k   targets found in the top k, over min(targets, k), averaged
    hit@k      the share of questions with at least one target in the top k
    MRR        mean of 1 / rank of the first target found (0 when none)
    cited P/R  with --answer: of the events the model cited, the share that are
               targets; of the targets retrieved, the share it cited
    declined   with --answer, on the none questions: the model cited nothing
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from app import db, llm, rag  # noqa: E402

TARGETS_SQL = f"""
SELECT e.id FROM events_effective e
WHERE {db.UPCOMING} AND {db.VISIBLE} AND lower(e.title) LIKE ANY(%(patterns)s)
"""


def cache_embeddings() -> None:
    """Embed each question once: vector and hybrid would otherwise both ask for the same
    vector, and the gateway allows 60 calls a minute per caller."""
    original, cache = llm.embed, {}

    def embed(client, texts, **kwargs):
        key = tuple(texts)
        if key not in cache:
            started = time.perf_counter()
            cache[key] = original(client, texts, **kwargs)
            EMBED_MS[key[0]] = (time.perf_counter() - started) * 1000
        return cache[key]
    llm.embed = embed


# How long each question's one real embedding call took, added to the retrieval time of
# every mode that needs it, so the cache does not make hybrid look free.
EMBED_MS: dict[str, float] = {}


def resolve(conn, target: list[str]) -> set[int]:
    patterns = [p.lower().replace("%", r"\%").replace("_", r"\_") + "%" for p in target]
    return {r["id"] for r in conn.execute(TARGETS_SQL, {"patterns": patterns}).fetchall()}


def score_retrieval(ids: list[int], targets: list[set[int]], k: int) -> dict:
    top = ids[:k]
    found = [any(i in t for i in top) for t in targets]
    first = next((rank for rank, i in enumerate(top, 1) if any(i in t for t in targets)), None)
    return {
        "found": sum(found),
        "recall": sum(found) / min(len(targets), k) if targets else None,
        "hit": bool(first),
        "rr": 1 / first if first else 0.0,
        "missed": [n for n, ok in enumerate(found) if not ok],
    }


def score_answer(cited: list[int], retrieved: list[int], targets: list[set[int]]) -> dict:
    relevant = set().union(*targets) if targets else set()
    cited_relevant = [i for i in cited if i in relevant]
    targets_retrieved = [t for t in targets if t & set(retrieved)]
    targets_cited = [t for t in targets_retrieved if t & set(cited)]
    return {
        "cited": len(cited),
        "precision": len(cited_relevant) / len(cited) if cited else None,
        "recall": len(targets_cited) / len(targets_retrieved) if targets_retrieved else None,
        "declined": not cited,
    }


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.fmean(values) if values else None


def pct(value) -> str:
    return "–" if value is None else f"{100 * value:.0f}%"


def git_commit() -> str | None:
    if os.environ.get("GIT_COMMIT"):
        return os.environ["GIT_COMMIT"]
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=HERE, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def run(conn, client, questions: list[dict], modes: list[str], k: int, answer: bool) -> dict:
    results: dict[str, list[dict]] = {m: [] for m in modes}
    skipped: list[str] = []
    chat_models: set[str] = set()
    for q in questions:
        targets, labels = [], []
        for target in q["targets"]:
            ids = resolve(conn, target)
            if ids:
                targets.append(ids)
                labels.append(target[0])
            else:
                skipped.append(f"{q['id']}: {target[0]}")
        if q["targets"] and not targets:
            continue                                  # every target has passed
        fts_query = rag.fts_query(conn, q["question"])
        # Embed up front, so each mode's own timing is the database alone; the modes that
        # need the vector are charged for the call.
        embed_ms = 0.0
        if any(m != "fts" for m in modes):
            llm.embed(client, [q["question"].strip()])
            embed_ms = EMBED_MS[q["question"].strip()]
        for mode in modes:
            started = time.perf_counter()
            rows, _, _ = rag.retrieve_for(conn, client, None, q["question"], mode=mode, top_events=k)
            elapsed = (time.perf_counter() - started) * 1000 + (embed_ms if mode != "fts" else 0.0)
            conn.rollback()                           # SET LOCAL ef_search ends with the transaction
            ids = [r["id"] for r in rows]
            item = {"id": q["id"], "kind": q["kind"], "question": q["question"], "labels": labels,
                    "targets": len(targets), "ms": elapsed, "fts_query": fts_query,
                    "top": [(r["id"], r["title"]) for r in rows], **score_retrieval(ids, targets, k)}
            if answer:
                if rows:
                    text, cited, _, chat_model, _ = rag.generate(client, q["question"], rows)
                    chat_models.add(chat_model)
                else:
                    text, cited = rag.NOTHING_MATCHED, []
                item["answer"] = text
                item.update({f"a_{key}": v for key, v in score_answer(cited, ids, targets).items()})
                relevant = set().union(*targets) if targets else set()
                title = {r["id"]: r["title"] for r in rows}
                item["a_extra"] = [title[i] for i in cited if i not in relevant]
            results[mode].append(item)
            print(f"  {mode:6} {q['id']:16} found {item['found']}/{len(targets)}"
                  + (f"  cited {item['a_cited']}" if answer else ""), file=sys.stderr)
    return {"results": results, "skipped": skipped, "chat_models": sorted(chat_models)}


def summarize(items: list[dict], answer: bool) -> dict:
    labelled = [i for i in items if i["kind"] != "none"]
    none = [i for i in items if i["kind"] == "none"]
    summary = {
        "questions": len(labelled),
        "recall": mean(i["recall"] for i in labelled),
        "hit": mean(float(i["hit"]) for i in labelled),
        "mrr": mean(i["rr"] for i in labelled),
        "ms": statistics.median(i["ms"] for i in items) if items else None,
        "empty": sum(1 for i in items if not i["top"]),
    }
    if answer:
        summary.update({
            "a_precision": mean(i["a_precision"] for i in labelled),
            "a_recall": mean(i["a_recall"] for i in labelled),
            "declined": mean(float(i["a_declined"]) for i in none),
            "none": len(none),
        })
    return summary


def report(data: dict, modes: list[str], k: int, answer: bool, meta: dict) -> str:
    results = data["results"]
    kinds = list(dict.fromkeys(i["kind"] for i in results[modes[0]]))
    lines = [
        "# Retrieval eval: vector vs full-text vs hybrid",
        "",
        f"Run {meta['when']} at commit `{meta['commit'] or 'unknown'}` against {meta['corpus']} upcoming events "
        f"({meta['chunks']} chunks). Questions: `eval/retrieval_questions.json` (labelled {meta['written']}). "
        f"k = {k}. Answer prompt version {rag.PROMPT_VERSION}. Embedding model: `{meta['embedding_model'] or 'n/a'}`."
        + (f" Chat model: `{meta['chat_model']}`." if answer else " Retrieval only (no `--answer`)."),
        "",
        "Produced by `backend/eval/run_retrieval_eval.py`. Every mode retrieves from the same chunks and "
        "hands the model the same prompt, so the differences below are retrieval's alone.",
        "",
        "## Summary",
        "",
        "| Mode | recall@%d | hit@%d | MRR | median retrieval ms | empty results |" % (k, k)
        + (" cited precision | cited recall | declined (none) |" if answer else ""),
        "|---|---|---|---|---|---|" + ("---|---|---|" if answer else ""),
    ]
    for mode in modes:
        s = summarize(results[mode], answer)
        row = (f"| **{mode}** | {pct(s['recall'])} | {pct(s['hit'])} | {s['mrr']:.2f} | {s['ms']:.0f} | "
               f"{s['empty']} |")
        if answer:
            row += f" {pct(s['a_precision'])} | {pct(s['a_recall'])} | {pct(s['declined'])} of {s['none']} |"
        lines.append(row)
    lines += ["", f"## recall@{k} by kind of question", "",
              "| Kind | questions | " + " | ".join(modes) + " |", "|---|---|" + "---|" * len(modes)]
    for kind in kinds:
        if kind == "none":
            continue
        n = sum(1 for i in results[modes[0]] if i["kind"] == kind)
        cells = [pct(mean(i["recall"] for i in results[m] if i["kind"] == kind)) for m in modes]
        lines.append(f"| {kind} | {n} | " + " | ".join(cells) + " |")

    lines += ["", "## Per question", "",
              f"Targets found in the top {k}, per mode. The full-text query is what Postgres searched for.", "",
              "| Question | kind | targets | " + " | ".join(modes) + " | full-text query |",
              "|---|---|---|" + "---|" * len(modes) + "---|"]
    by_id = {m: {i["id"]: i for i in results[m]} for m in modes}
    for item in results[modes[0]]:
        cells = []
        for m in modes:
            other = by_id[m][item["id"]]
            cell = "–" if item["kind"] == "none" else f"{other['found']}/{other['targets']}"
            if answer:
                cell += f", cited {other['a_cited']}"
            cells.append(cell)
        query = (item["fts_query"] or "(nothing left)").replace("|", "\\|")
        lines.append(f"| {item['question']} | {item['kind']} | {item['targets']} | " + " | ".join(cells)
                     + f" | `{query}` |")

    lines += ["", "## Misses", "", "Targets a mode did not retrieve in its top k.", ""]
    for m in modes:
        misses = [f"{i['id']}: {i['labels'][n]}" for i in results[m] for n in i["missed"]]
        lines.append(f"- **{m}** ({len(misses)}): " + ("; ".join(misses) if misses else "none"))
    if data["skipped"]:
        lines += ["", "## Skipped targets", "", "No upcoming event matches these any more:", ""]
        lines += [f"- {s}" for s in data["skipped"]]
    if answer:
        lines += ["", "## Cited beyond the labels", "",
                  "Events the model recommended that are not targets: a wrong recommendation, or one "
                  "the labels missed. Read these before trusting cited precision.", ""]
        for m in modes:
            extra = [f"{i['id']}: {t}" for i in results[m] for t in i.get("a_extra", [])]
            lines.append(f"- **{m}** ({len(extra)}): " + ("; ".join(extra) if extra else "none"))
        lines += ["", "## Answers to the none questions", ""]
        for m in modes:
            for i in results[m]:
                if i["kind"] == "none":
                    lines.append(f"- **{m}**, {i['question']} (cited {i['a_cited']}): {i['answer']}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--questions", default=str(HERE / "retrieval_questions.json"))
    parser.add_argument("--modes", default=",".join(rag.RETRIEVAL_MODES))
    parser.add_argument("--k", type=int, default=rag.TOP_EVENTS)
    parser.add_argument("--answer", action="store_true", help="also generate answers and score citations")
    parser.add_argument("--out", default=None, help="write the Markdown report here (default: stdout)")
    args = parser.parse_args(argv)
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]

    cache_embeddings()
    spec = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    with db.connect() as conn, httpx.Client() as client:
        mode = llm.gateway_mode(client)
        if mode != "proxy" and any(m != "fts" for m in modes) | args.answer:
            print(f"llm-service is {mode or 'unreachable'}; vector, hybrid and --answer need proxy mode",
                  file=sys.stderr)
            return 1
        counts = conn.execute(f"""
            SELECT (SELECT count(*) FROM events_effective e WHERE {db.UPCOMING} AND {db.VISIBLE}) AS corpus,
                   (SELECT count(*) FROM event_chunks) AS chunks,
                   (SELECT max(embedding_model) FROM event_chunks) AS embedding_model""").fetchone()
        data = run(conn, client, spec["questions"], modes, args.k, args.answer)
    meta = {"when": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "commit": git_commit(),
            "written": spec.get("written"), "chat_model": ", ".join(data["chat_models"]) or None,
            **counts}
    text = report(data, modes, args.k, args.answer, meta)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
