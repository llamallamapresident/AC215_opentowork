"""dev/coverage_gaps.py: which functions a coverage report says no test runs. A made-up
module and report, so no test run is needed to produce one."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dev"))

import coverage_gaps  # noqa: E402

SOURCE = '''﻿"""A module with a byte-order mark, like app/signals.py."""


def tested(x):
    return x + 1


def untested(x):
    y = x * 2
    return y


class Box:
    def half(self, x):
        if x:
            return x / 2
        return 0

    def outer(self):
        def inner():
            return 1
        return inner()
'''
# Line numbers of SOURCE: tested 4-5, untested 8-10, Box 13, half 14-17, outer 19-22 (inner 20-21).
EXECUTED = [1, 4, 5, 8, 13, 14, 15, 16, 19]
MISSING = [9, 10, 17, 20, 21, 22]


def report(path: str) -> dict:
    statements = len(EXECUTED) + len(MISSING)
    return {"totals": {"percent_covered": 100 * len(EXECUTED) / statements},
            "files": {path: {"executed_lines": EXECUTED, "missing_lines": MISSING,
                             "summary": {"percent_covered": 100 * len(EXECUTED) / statements,
                                         "num_statements": statements, "missing_lines": len(MISSING)}}}}


def test_functions_own_their_lines_and_nested_ones_are_their_own():
    names = dict(coverage_gaps.functions(SOURCE.lstrip("﻿")))
    assert set(names) == {"tested", "untested", "Box.half", "Box.outer", "Box.outer.inner"}
    assert 20 not in names["Box.outer"] and 20 in names["Box.outer.inner"]


def test_gaps_names_untested_and_partly_tested_functions(tmp_path):
    (tmp_path / "mod.py").write_text(SOURCE, encoding="utf-8")
    result = coverage_gaps.gaps(report("mod.py"), tmp_path, threshold=80)
    (module,) = result["modules"]
    assert module["untested"] == ["untested", "Box.outer", "Box.outer.inner"]
    assert [name for name, _ in module["partial"]] == ["Box.half"]
    text = coverage_gaps.markdown(result, "Example", 80)
    assert "Never run by a test: `untested`, `Box.outer`, `Box.outer.inner`." in text
    assert "`Box.half` (75%)" in text


def test_a_module_above_the_threshold_lists_only_what_never_runs(tmp_path):
    (tmp_path / "mod.py").write_text(SOURCE, encoding="utf-8")
    module = coverage_gaps.gaps(report("mod.py"), tmp_path, threshold=50)["modules"][0]
    assert module["untested"] and module["partial"] == []
