"""CLI: `python -m synth simulate [--users N --events N --days D --seed S --out DIR --quick]`.

One command, three scenarios on the same population and seed, three charts:

    learning   interest shift OFF    learning_curve.svg   does personalization learn?
    rescue     naive priors, no shift refit_rescue.svg    does the weight refit matter?
    shift      interest shift ON     adaptation.svg       does it follow a changed taste?

Writes report.md, results.json and the SVGs to --out (default results/ next to
this package). --quick is the CI size: small enough to run in seconds, big
enough that the policies still separate.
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
    sim = sub.add_parser("simulate", help="run the three-scenario simulation and write the report")
    sim.add_argument("--users", type=int, default=200)
    sim.add_argument("--events", type=int, default=600)
    sim.add_argument("--days", type=int, default=14)
    sim.add_argument("--seed", type=int, default=7)
    sim.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "results"))
    sim.add_argument("--quick", action="store_true",
                     help="the CI size: 24 users, 160 events, 8 days")
    args = parser.parse_args(argv)

    if args.quick:
        args.users, args.events, args.days = 24, 160, 8
    size = dict(users_n=args.users, events_n=args.events, days=args.days, seed=args.seed)
    learning = simulate.run(shift=False, **size)
    # The wrong-priors runs need only the personalized policy: the shipped-priors
    # line on their chart is the learning run's. The never-refit twin isolates
    # what the refit itself contributes to the recovery.
    rescue = simulate.run(shift=False, engagement_priors=simulate.NAIVE_PRIORS,
                          policies=("personalized",), **size)
    rescue_norefit = simulate.run(shift=False, refit=False,
                                  engagement_priors=simulate.NAIVE_PRIORS,
                                  policies=("personalized",), **size)
    shifted = simulate.run(shift=True, **size)
    head = report.write(learning, shifted, rescue, rescue_norefit, args.out)
    print(json.dumps({
        "out": str(args.out),
        "headline": head,
        "adaptation_days": {"surfaced": shifted["adaptation"]["surfaced"],
                            "matched": shifted["adaptation"]["matched"]},
        "rescue_recovers_to": report.final_third_mean(rescue["policies"]["personalized"]["hit10"]),
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
