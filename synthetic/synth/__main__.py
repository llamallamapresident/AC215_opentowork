"""CLI: `python -m synth simulate [--users N --events N --days D --seed S --out DIR --quick]`.

Runs the five-policy simulation and writes report.md, results.json and
learning_curve.svg to --out (default results/ next to this package). --quick is
the CI size: small enough to run in seconds, big enough that the policies still
separate.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report, simulate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="synth", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sim = sub.add_parser("simulate", help="run the five-policy simulation and write the report")
    sim.add_argument("--users", type=int, default=60)
    sim.add_argument("--events", type=int, default=400)
    sim.add_argument("--days", type=int, default=14)
    sim.add_argument("--seed", type=int, default=7)
    sim.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "results"))
    sim.add_argument("--quick", action="store_true",
                     help="the CI size: 24 users, 160 events, 8 days")
    args = parser.parse_args(argv)

    if args.quick:
        args.users, args.events, args.days = 24, 160, 8
    results = simulate.run(users_n=args.users, events_n=args.events,
                           days=args.days, seed=args.seed)
    head = report.write(results, args.out)
    print(json.dumps({"out": str(args.out), "headline": head,
                      "adaptation_days": {"surfaced": results["adaptation"]["surfaced"],
                                          "matched": results["adaptation"]["matched"]}}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
