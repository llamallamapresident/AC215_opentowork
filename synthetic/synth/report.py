"""Write the results: report.md (the story), results.json (the numbers), and the
three charts (separate SVG files because GitHub strips inline SVG from Markdown,
hand-rolled because a plotting dependency buys nothing a few polylines don't).

One chart per question, so no chart answers two:

    learning_curve.svg  does personalization learn? (the no-shift run)
    refit_rescue.svg    does the weight refit matter? (shipped vs naive priors)
    adaptation.svg      does it follow a taste that changes? (the shift run)
"""
from __future__ import annotations

import json
from pathlib import Path

from .metrics import final_third_mean, headline

# One colour per policy, one hex serving GitHub's light and dark page alike.
# The chromatic three pass every check of the dataviz validator on both surfaces
# (CVD ΔE >= 25 on the worst pair, >= 3:1 contrast); the reference bounds
# (random floor, oracle ceiling) are additionally dashed, so identity never
# rides on hue alone. Chronological is left off the charts deliberately: it sits
# in the same band as random and only crowded the baselines; the table keeps it.
COLOURS = {
    "random": "#898781", "population": "#e25f2b",
    "personalized": "#2a78d6", "oracle": "#7c6ce0",
    # The wrong-priors chart has no population/random lines, so it reuses the
    # orange for its contender and the gray-dashed convention for its bound.
    "naive priors": "#e25f2b", "naive, never refit": "#898781",
}
MUTED = "#898781"  # axis/label/marker ink, legible on both themes


def _chart(series: list[tuple[str, list, float, bool]], days: int, *, title: str,
           markers: list[tuple[int, str | None]] = (), y_top: float | None = None,
           width: int = 720, height: int = 360) -> str:
    """One line chart. `series` is (label, values-by-day, stroke-width, dashed)
    in draw order; colours come from the label. `markers` are dotted verticals,
    all identical; a marker's label is drawn only when given (one concept gets
    one name — repeated markers of the same kind are named once, in the title).
    """
    pad_l, pad_r, pad_t, pad_b = 48, 128, 30, 36
    plot_w, plot_h = width - pad_l - pad_r, height - pad_t - pad_b
    top = y_top or max((v for _, s, _, _ in series for v in s if v is not None), default=1.0) * 1.15
    top = max(0.2, min(1.0, top))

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
                      f'font-size="11" fill="{MUTED}">{v:.1f}</text>')
        v += step
    for d in range(0, days, 2):
        labels.append(f'<text x="{x(d):.1f}" y="{height - 14}" text-anchor="middle" '
                      f'font-size="11" fill="{MUTED}">{d}</text>')

    for day_i, text in markers:
        mx = x(day_i)
        grid.append(f'<line x1="{mx:.1f}" y1="{pad_t + 2}" x2="{mx:.1f}" y2="{pad_t + plot_h}" '
                    f'stroke="{MUTED}" stroke-width="1" stroke-dasharray="2 4"/>')
        if text:
            labels.append(f'<text x="{mx + 4:.1f}" y="{pad_t + 12}" font-size="10" '
                          f'fill="{MUTED}">{text}</text>')

    # Direct labels at each line's end, nudged apart when two lines finish close.
    ends = {label: next((y(v) for v in reversed(s) if v is not None), pad_t + plot_h)
            for label, s, _, _ in series}
    label_y, prev = {}, -1e9
    for label in sorted(ends, key=lambda p: ends[p]):
        label_y[label] = max(ends[label], prev + 16.0)
        prev = label_y[label]

    lines, legend = [], []
    for label, s, wide, dashed in series:
        pts = " ".join(f"{x(d):.1f},{y(v):.1f}" for d, v in enumerate(s) if v is not None)
        dash = ' stroke-dasharray="6 5"' if dashed else ""
        lines.append(f'<polyline points="{pts}" fill="none" stroke="{COLOURS[label]}" '
                     f'stroke-width="{wide}" stroke-linejoin="round"{dash}/>')
        ly = label_y[label]
        legend.append(f'<line x1="{pad_l + plot_w + 8}" y1="{ly:.1f}" x2="{pad_l + plot_w + 28}" '
                      f'y2="{ly:.1f}" stroke="{COLOURS[label]}" stroke-width="{wide}"{dash}/>')
        legend.append(f'<text x="{pad_l + plot_w + 34}" y="{ly + 4:.1f}" font-size="12" '
                      f'fill="{MUTED}">{label}</text>')

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'font-family="system-ui, sans-serif">\n'
        f'<text x="{pad_l}" y="16" font-size="12" fill="{MUTED}">{title}</text>\n'
        f'<text x="{(pad_l + plot_w) / 2:.0f}" y="{height - 2}" text-anchor="middle" '
        f'font-size="11" fill="{MUTED}">day</text>\n'
        + "\n".join(grid + labels + lines + legend) + "\n</svg>\n"
    )


def _refit_days(results: dict) -> list[int]:
    return [r["day"] for r in (results.get("offline") or {}).get("refits") or []]


def svg_learning_curve(learning: dict) -> str:
    days = learning["config"]["days"]
    refits = _refit_days(learning)
    series = [
        ("random", learning["policies"]["random"]["hit10"], 2.5, True),
        ("population", learning["policies"]["population"]["hit10"], 2.5, False),
        ("personalized", learning["policies"]["personalized"]["hit10"], 3, False),
        ("oracle", learning["policies"]["oracle"]["hit10"], 2.5, True),
    ]
    title = (f'hit-rate@10 by day, no interest shift; dashed = bounds; dotted verticals = '
             f'engagement-weight refits (days {", ".join(map(str, refits))})')
    return _chart(series, days, title=title, markers=[(d, None) for d in refits])


def svg_refit_rescue(learning: dict, rescue: dict, rescue_norefit: dict) -> str:
    days = learning["config"]["days"]
    refits = _refit_days(rescue)
    series = [
        ("naive, never refit", rescue_norefit["policies"]["personalized"]["hit10"], 2.5, True),
        ("naive priors", rescue["policies"]["personalized"]["hit10"], 2.5, False),
        ("personalized", learning["policies"]["personalized"]["hit10"], 3, False),
    ]
    title = (f'personalized hit-rate@10 under a deliberately wrong engagement ladder; '
             f'dotted verticals = weight refits (days {", ".join(map(str, refits))})')
    return _chart(series, days, title=title, markers=[(d, None) for d in refits])


def svg_adaptation(shifted: dict) -> str:
    days = shifted["config"]["days"]
    exposure = shifted["adaptation"]["exposure"]
    series = [
        ("population", exposure["population"], 2.5, False),
        ("personalized", exposure["personalized"], 3, False),
    ]
    if "oracle" in exposure:
        series.append(("oracle", exposure["oracle"], 2.5, True))
    title = "share of shifted users' top-10 given to their NEW topic, by day"
    return _chart(series, days, title=title,
                  markers=[(shifted["adaptation"]["shift_day"], "interest shift")])


def _fmt(v, pct: bool = False) -> str:
    if v is None:
        return "—"
    return f"{100 * v:.1f}%" if pct else f"{v}"


def _mean(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def write(learning: dict, shifted: dict, rescue: dict, rescue_norefit: dict,
          out_dir: str | Path) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    head = headline(learning)
    learning["headline"] = head

    (out / "results.json").write_text(
        json.dumps({"learning": learning, "shift": shifted, "rescue": rescue,
                    "rescue_no_refit": rescue_norefit}, indent=2, default=str), encoding="utf-8")
    (out / "learning_curve.svg").write_text(svg_learning_curve(learning), encoding="utf-8")
    (out / "refit_rescue.svg").write_text(
        svg_refit_rescue(learning, rescue, rescue_norefit), encoding="utf-8")
    (out / "adaptation.svg").write_text(svg_adaptation(shifted), encoding="utf-8")

    cfg = learning["config"]
    adapt = shifted["adaptation"]
    fit = learning.get("fit") or {}
    info = fit.get("info") or {}
    lift = (head["personalized"]["hit10"] / head["population"]["hit10"] - 1
            if head["population"]["hit10"] else None)
    slots = _mean(learning["policies"]["personalized"]["top10_slots"]) or 0
    noise = (head["personalized"]["hit10"] * (1 - head["personalized"]["hit10"]) / slots) ** 0.5 if slots else 0
    refit_days = ", ".join(map(str, _refit_days(learning))) or "—"
    max_delta = max((abs(fit["weights"][k] - fit["priors"].get(k, 0.0)) for k in fit.get("weights") or {}),
                    default=None)

    r_fit = rescue.get("fit") or {}
    r_first = min(_refit_days(rescue), default=None)
    r_hit = rescue["policies"]["personalized"]["hit10"]
    r_before = _mean(r_hit[:r_first]) if r_first else None
    r_after = final_third_mean(r_hit)
    s_before = _mean(learning["policies"]["personalized"]["hit10"][:r_first]) if r_first else None

    lines = [
        "# Synthetic-population results",
        "",
        f"`python -m synth simulate --users {cfg['users']} --events {cfg['events']} "
        f"--days {cfg['days']} --seed {cfg['seed']}` — regenerate with the same seed to",
        "reproduce. One command runs three scenarios on the same population: the learning",
        "story (no interest shift), the refit rescue (naive engagement priors), and the",
        "adaptation story (30% of users shift tastes mid-sim). One chart per question.",
        "",
        "## 1. Does personalization learn? (no-shift run)",
        "",
        "![Learning curves](learning_curve.svg)",
        "",
        "Policies over the identical population (same users, same session schedule, same",
        "reaction dice): **personalized** against **population** (the best uniform",
        "treatment — the gap between them is the gain personalization has to prove),",
        "**random** (floor) and **oracle** (true tastes, ceiling) as dashed bounds.",
        "Chronological sits in random's band and is kept to the table. Each day scores",
        f"about {slots:.0f} top-10 cards, so day-to-day wiggle of ±{noise:.1%} is sampling",
        "noise, not signal; read the settled means:",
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
        f"Personalized beats the best uniform treatment by **{_fmt(lift, pct=True)}**",
        "relative hit-rate@10; the remaining gap to the oracle is what better signals and",
        "the similarity discount (v2) still have to earn.",
        "",
        f"The dotted verticals are the offline pass's engagement-weight refits (days {refit_days};",
        "population tastes recompute nightly and get no marker). **No step change is visible",
        "at them, and none should be**: the shipped priors are already near-optimal on this",
        f"simulator — the last refit moved no weight by more than {max_delta:+.2f}" if max_delta is not None else "",
        f"(in-sample AUC {info.get('auc')} fitted vs {info.get('prior_auc')} for the priors),"
        if info.get("auc") else "",
        "so the refit is insurance, not a correction. The test suite pins this down: a",
        "paired same-seed run with refits disabled lands within noise of this one",
        "(`test_refit_is_neutral_with_shipped_priors`). What a wrong ladder would do —",
        "and why it cannot do much — is the next section.",
        "",
        "## 2. What if the engagement priors are wrong? (the robustness scenario)",
        "",
        "![Wrong priors](refit_rescue.svg)",
        "",
        "Same population, same days, but the orange runs ship a deliberately miscalibrated",
        "ladder (`simulate.NAIVE_PRIORS`): the plausible rookie mistake that **all engagement",
        "is interest** — dwell overweighted, an active swipe-away scored as fascination",
        "(+1.2 instead of −2.2), repeated ignored impressions scored as nothing. We expected",
        "a refit-rescue story; the simulation told a better one, in two parts:",
    ]
    if r_before is not None and r_after is not None:
        w = r_fit.get("weights") or {}
        nr_after = final_third_mean(rescue_norefit["policies"]["personalized"]["hit10"])
        lines += [
            "",
            f"**The damage is real but bounded.** Before the first refit (day {r_first}) the wrong",
            f"ladder averages **{r_before:.1%}** against the shipped priors' **{s_before:.1%}** — misread",
            "implicit signals really do promote what users flick away. But it settles at",
            f"**{r_after:.1%}**, within a couple of points of the shipped run's "
            f"{head['personalized']['hit10']:.1%}.",
            "",
            f"**The healer is the architecture more than the refit.** The gray dashed twin never",
            f"refits and still settles at **{nr_after:.1%}** — the refit's own contribution is the",
            f"orange-minus-gray gap, {(r_after - nr_after):+.1%}, within noise. What actually heals the",
            "run: explicit outcomes enter the totals at confidence 1.0 and **replace** a pair's",
            "implicit entry outright, so a wrong ladder's influence shrinks as real history",
            "accumulates. Implicit evidence is junior by design; this scenario is that design",
            "surviving its own worst case.",
            "",
            f"The refit still learns the right directions from the data — `pass_` moves",
            f"{w.get('pass_', 0) - 1.2:+.2f} off its wrong prior to {w.get('pass_', 0):+.2f}, `seen_unmoved` is learned",
            f"back below zero ({w.get('seen_unmoved', 0):+.2f}) — and a loose-shrink diagnostic fit puts the",
            "data's own `pass_` near 0: on this simulator a pass is weakly informative,",
            "because lurkers routinely pass events they later RSVP to. So the shipped −2.2",
            "survives by shrinkage where the data is agnostic, and the honest takeaway is",
            "that implicit-ladder calibration is not load-bearing here. The refit machinery",
            "stays: a lurker-heavy real population leaves implicit signals in charge of far",
            "more of the feed than this simulator does, and there the correction has teeth.",
        ]
    else:
        lines += ["(the rescue run produced no refit on this configuration — see results.json)"]
    lines += [
        "",
        "## 3. Does it follow a taste that changes? (the shift run)",
        "",
        "![Adaptation](adaptation.svg)",
        "",
        f"{adapt['shifted_users']} of {cfg['users']} users swap to a new topic on day",
        f"{adapt['shift_day']} (the old one starts to grate). The chart shows the share of",
        "their top-10 each ranker gives the NEW topic: the crowd ranking cannot react at",
        "all (orange, flat), the oracle jumps instantly to the ideal share (violet,",
        "dashed), and the personalized ranker climbs from the crowd's level toward the",
        f"oracle's: it **surfaces** the topic in {_fmt(adapt['surfaced'])} day(s), **matches** the crowd in",
        f"{_fmt(adapt['matched'])} day(s), and ends the window at "
        f"{_fmt((adapt['exposure']['personalized'] or [None])[-1], pct=True)} against the crowd's "
        f"{_fmt((adapt['exposure']['population'] or [None])[-1], pct=True)}"
        + (f" (oracle: {_fmt((adapt['exposure'].get('oracle') or [None])[-1], pct=True)})"
           if adapt["exposure"].get("oracle") else "") + ".",
        "A ranker that learns only from what it already shows can lag a shifted taste in",
        "a more siloed population than this one; DESIGN.md's planned exploration slot",
        "stays the insurance for that case.",
        "",
        "## The engagement fit, in numbers",
        "",
    ]
    if fit.get("weights"):
        lines += [
            f"Last refit of the no-shift run (day {info.get('day')}): {info.get('n')} shown pairs, "
            f"{info.get('positives')} converted.",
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
        "- Read the pairwise-accuracy column with care: it conditions on sessions where",
        "  a yes and a no were BOTH seen. A good ranker buries what the user would",
        "  dislike, so its surviving pairs are rare near-ties and the column sinks as",
        "  the ranking improves — exposure bias, not worse ordering. Hit-rate@10 and",
        "  engagement rate are the headline metrics; pairwise is kept for the",
        "  unpersonalized baselines, where exposure is policy-independent.",
        "- The population baseline is non-degenerate BY DESIGN: archetype sizes skew",
        "  and every user shares mild universal tastes (free food, evenings; see",
        "  `users.SHARED`), so the crowd ranking beats chronological and random the way",
        "  a real campus's would. The personalization gain is therefore the",
        "  personalized-minus-population gap, not the gap to random. (An earlier draft",
        "  used perfectly balanced, opposed archetypes; the crowd's per-tag means",
        "  cancelled to ~0 and the population policy degenerated to chronological —",
        "  a knife-edge case that flattered nothing but measured nothing either.)",
        "- `rebuild` vs incremental totals agreed to "
        f"{learning.get('rebuild_max_difference', 0):.2e} at the end of the no-shift run",
        "  (the `--check` invariant, exercised in-process).",
        "",
    ]
    (out / "report.md").write_text("\n".join(line for line in lines if line is not None),
                                   encoding="utf-8")
    return head
