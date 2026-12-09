"""What the tests do not reach, by module and by function, from a coverage report.

    uv run pytest --cov && uv run coverage json -o coverage.json
    uv run python dev/coverage_gaps.py coverage.json [--threshold 80] [--title "Backend"]

Prints Markdown: every module with its line coverage, then the functions no test runs
at all (in any module), and for each module under --threshold also the ones a test
runs only part of (with how much). CI appends it to the run summary (backend.yml, llm-service.yml), and
docs/milestone5/coverage.md is written from it. Standard library only, so any
service's workflow can run it on its own report (llm-service.yml does).
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

PARTIAL_SHOWN = 8   # partly tested functions listed per module, least covered first


def functions(source: str) -> list[tuple[str, set[int]]]:
    """(qualified name, the lines that are its own) for every function and method:
    a nested function's lines belong to it, not to the function around it."""
    tree = ast.parse(source)
    found: list[tuple[str, set[int]]] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{child.name}"
                own = set(range(child.lineno, (child.end_lineno or child.lineno) + 1))
                for inner in ast.walk(child):
                    if inner is not child and isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        own -= set(range(inner.lineno, (inner.end_lineno or inner.lineno) + 1))
                found.append((name, own))
                visit(child, f"{name}.")
            elif isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def gaps(report: dict, base: Path, threshold: float) -> dict:
    """{"total": percent, "modules": [{path, percent, statements, missing, untested, partial}]}"""
    modules = []
    for path, data in sorted(report["files"].items()):
        summary = data["summary"]
        executed, missing = set(data["executed_lines"]), set(data["missing_lines"])
        percent = summary["percent_covered"]
        module = {"path": path, "percent": round(percent, 1), "statements": summary["num_statements"],
                  "missing": summary["missing_lines"], "untested": [], "partial": []}
        source_file = (base / path) if not Path(path).is_absolute() else Path(path)
        if missing and source_file.exists():
            for name, own in functions(source_file.read_text(encoding="utf-8-sig")):
                run, not_run = own & executed, own & missing
                # A def line always executes on import; the body is what tells.
                body = len(run) - 1
                if not not_run:
                    continue
                if body <= 0:
                    module["untested"].append(name)
                elif percent < threshold:
                    module["partial"].append((name, round(100 * len(run) / (len(run) + len(not_run)))))
            module["partial"].sort(key=lambda item: item[1])
        modules.append(module)
    return {"total": round(report["totals"]["percent_covered"], 1), "modules": modules}


def markdown(result: dict, title: str, threshold: float) -> str:
    lines = [f"## {title}: what the tests do not reach", "",
             f"{result['total']}% of lines overall. Below the table: every function no test runs, and for "
             f"modules under {threshold:g}% also the functions only partly run.", "",
             "| Module | Lines | Covered | Not run |", "|---|---:|---:|---:|"]
    for m in sorted(result["modules"], key=lambda m: m["percent"]):
        lines.append(f"| `{m['path']}` | {m['statements']} | {m['percent']}% | {m['missing']} |")
    for m in sorted(result["modules"], key=lambda m: m["percent"]):
        if m["percent"] >= threshold and not m["untested"]:
            continue
        lines += ["", f"### `{m['path']}` ({m['percent']}%)", ""]
        if m["untested"]:
            lines.append("Never run by a test: " + ", ".join(f"`{name}`" for name in m["untested"]) + ".")
        if m["partial"]:
            shown = m["partial"][:PARTIAL_SHOWN]
            more = len(m["partial"]) - len(shown)
            lines.append("Partly run: " + ", ".join(f"`{name}` ({pct}%)" for name, pct in shown)
                         + (f", and {more} more" if more > 0 else "") + ".")
        if not m["untested"] and not m["partial"]:
            lines.append("Every function is run; the lines not run are module-level code or branches.")
    if not any(m["untested"] or m["percent"] < threshold for m in result["modules"]):
        lines += ["", f"Every function is run by at least one test, and every module is above {threshold:g}%: "
                      "the lines not run are branches inside tested functions (error paths, mostly)."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("report", help="coverage.json from `coverage json`")
    parser.add_argument("--threshold", type=float, default=80.0, help="list functions for modules under this percent")
    parser.add_argument("--title", default="Coverage")
    parser.add_argument("--base", default=".", help="the directory the report's paths are relative to")
    args = parser.parse_args(argv)
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    sys.stdout.write(markdown(gaps(report, Path(args.base), args.threshold), args.title, args.threshold))
    return 0


if __name__ == "__main__":
    sys.exit(main())
