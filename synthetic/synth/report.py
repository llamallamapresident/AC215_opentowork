"""Write the results: report.md (the story), results.json (the numbers),
learning_curve.svg (the picture; a separate file because GitHub strips inline
SVG from Markdown, and hand-rolled because a plotting dependency buys nothing
a few polylines don't)."""
from __future__ import annotations

import json
from pathlib import Path

from .metrics import headline

# One colour per policy, mid-lightness so they read on light and dark themes.
COLOURS = {
    "random": "#9ca3af", "chronological": "#e8a33d", "population": "#4e8fd9",
    "personalized": "#2eaf7d", "oracle": "#a06cd5",
}


def svg_learning_curve(results: dict, metric: str = "hit10",
                       width: int = 720, height: int = 360) -> str:
    days = results["config"]["days"]
    pad_l, pad_r, pad_t, pad_b = 48, 150, 24, 36
    plot_w, plot_h = width - pad_l - pad_r, height - pad_t - pad_b
    series = {p: m[metric] for p, m in results["policies"].items()}
    top = max((v for s in series.values() for v in s if v is not None), default=1.0)
    top = max(0.2, min(1.0, top * 1.15))

    def x(day: float) -> float:
        return pad_l + plot_w * day / max(1, days - 1)

    def y(v: float) -> float:
        return pad_t + plot_h * (1 - v / top)

    grid, labels = [], []
    step = 0.1 if top > 0.3 else 0.05
    v = 0.0
    while v <= top + 1e-9:
        grid.append(f'<line x1="{pad_l}" y1="{y(v):.1f}" x2="{pad_l + plot_w}" y2="{y(v):.1f}" '
                    f'stroke="#88888833" stroke-width="1"/>')
        labels.append(f'<text x="{pad_l - 6}" y="{y(v) + 4:.1f}" text-anchor="end" '
                      f'font-size="11" fill="#888888">{v:.1f}</text>')
        v += step
    for d in range(0, days, 2):
        labels.append(f'<text x="{x(d):.1f}" y="{height - 14}" text-anchor="middle" '
                      f'font-size="11" fill="#888888">{d}</text>')

    lines, legend = [], []
    for i, (policy, s) in enumerate(series.items()):
        pts = " ".join(f"{x(d):.1f},{y(v):.1f}" for d, v in enumerate(s) if v is not None)
        lines.append(f'<polyline points="{pts}" fill="none" stroke="{COLOURS[policy]}" '
                     f'stroke-width="2.5" stroke-linejoin="round"/>')
        ly = pad_t + 16 + i * 20
        legend.append(f'<line x1="{pad_l + plot_w + 12}" y1="{ly - 4}" x2="{pad_l + plot_w + 34}" '
                      f'y2="{ly - 4}" stroke="{COLOURS[policy]}" stroke-width="3"/>')
        legend.append(f'<text x="{pad_l + plot_w + 40}" y="{ly}" font-size="12" '
                      f'fill="#888888">{policy}</text>')

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'font-family="system-ui, sans-serif">\n'
        f'<text x="{pad_l}" y="{pad_t - 8}" font-size="12" fill="#888888">'
        f'hit-rate@10 by day (positives per top-10 card shown)</text>\n'
        f'<text x="{(pad_l + plot_w) / 2:.0f}" y="{height - 2}" text-anchor="middle" '
        f'font-size="11" fill="#888888">day</text>\n'
        + "\n".join(grid + labels + lines + legend) + "\n</svg>\n"
    )


def _fmt(v, pct: bool = False) -> str:
    if v is None:
        return "—"
    return f"{100 * v:.1f}%" if pct else f"{v}"


def write(results: dict, out_dir: str | Path) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    head = headline(results)
    results["headline"] = head

    (out / "results.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    (out / "learning_curve.svg").write_text(svg_learning_curve(results), encoding="utf-8")

    cfg = results["config"]
    adapt = results["adaptation"]
    fit = results.get("fit") or {}
    info = fit.get("info") or {}
    lift = (head["personalized"]["hit10"] / head["population"]["hit10"] - 1
            if head["population"]["hit10"] else None)

    lines = [
        "# Synthetic-population results",
        "",
        f"`python -m synth simulate --users {cfg['users']} --events {cfg['events']} "
        f"--days {cfg['days']} --seed {cfg['seed']}` — regenerate with the same seed to reproduce.",
        "",
        "Five ranking policies over the identical simulated population (same users, same",
        "session schedule, same reaction dice): the gap between **personalized** and",
        "**population** is the gain from personalization over the best uniform treatment;",
        "**oracle** (true tastes) is the ceiling; **chronological** is the app before this work.",
        "",
        "![Learning curves](learning_curve.svg)",
        "",
        "## Settled performance (mean over the final third of days)",
        "",
        "| policy | hit-rate@10 | engagement rate | pairwise accuracy | cumulative positives |",
        "|---|---|---|---|---|",
    ]
    for policy in ("random", "chronological", "population", "personalized", "oracle"):
        h = head[policy]
        lines.append(f"| {policy} | {_fmt(h['hit10'], pct=True)} | {_fmt(h['engagement'], pct=True)} "
                     f"| {_fmt(h['pairwise'], pct=True)} | {h['cum_positives']} |")
    lines += [
        "",
        f"Personalized beats the best uniform treatment by "
        f"**{_fmt(lift, pct=True)}** relative hit-rate@10; the remaining gap to the",
        "oracle is what better signals and the similarity discount (v2) still have to earn.",
        "",
        "## Adapting to an interest shift (intra-user heterogeneity)",
        "",
        f"{adapt['shifted_users']} of {cfg['users']} users swap their taste to a new topic on",
        f"day {adapt['shift_day']} (the old one starts to grate). Days until the personalized",
        f"ranker **surfaces** the new topic (≥5% of its top-10): "
        f"**{adapt['surfaced'] if adapt['surfaced'] is not None else 'not in-window'}**; days until it",
        f"**matches** the crowd ranking's exposure of it: "
        f"**{adapt['matched'] if adapt['matched'] is not None else 'not in-window'}**. The gap is the",
        "exploration problem: a ranker that learns only from what it already shows is slow",
        "to discover a taste it has no reason to serve. DESIGN.md's planned exploration",
        "slot is the fix; this measures why it is worth building.",
        "",
        "## The engagement fit (offline pass)",
        "",
    ]
    if fit.get("weights"):
        lines += [
            f"Refit on day {info.get('day')} from {info.get('n')} shown pairs "
            f"({info.get('positives')} converted); in-sample AUC **{info.get('auc')}** "
            f"against **{info.get('prior_auc')}** for the hand-set priors on the same pairs "
            "(the priors are already close; the fit is there for when real users are not).",
            "",
            "| feature | prior | fitted |",
            "|---|---|---|",
        ]
        for k in fit["priors"]:
            lines.append(f"| {k} | {fit['priors'][k]:+.2f} | {fit['weights'].get(k, 0):+.2f} |")
    else:
        lines.append("Not enough pairs to refit on this run; the hand-set priors were used throughout.")
    lines += [
        "",
        "## Honest limitations",
        "",
        "- The choice model's affinity is `taste · tags`, the same linear form the ranker",
        "  assumes, so absolute lift is optimistic. The ordering of policies and the gaps",
        "  to the oracle and the uniform baseline are the meaningful readings, not the",
        "  absolute hit rates.",
        "- Synthetic users do not get bored, lie, or share accounts; real engagement is",
        "  noisier in ways no simulator anticipates.",
        "- `population` barely beats `chronological` HERE because the archetypes' tastes",
        "  are balanced and opposed, so the crowd's per-tag means cancel toward zero. A",
        "  real campus skews (free food is universally loved), so the population prior",
        "  should do better in production than in this worst case for it.",
        "- `rebuild` vs incremental totals agreed to "
        f"{results.get('rebuild_max_difference', 0):.2e} at the end of the run (the",
        "  `--check` invariant, exercised in-process).",
        "",
    ]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return head
