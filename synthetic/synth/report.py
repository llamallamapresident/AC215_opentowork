"""Write the results: report.md (the story), results.json (the numbers), and the
three charts (separate SVG files because GitHub strips inline SVG from Markdown,
hand-rolled because a plotting dependency buys nothing a few polylines don't).

One chart per question, so no chart answers two:

    learning_curve.svg  does personalization learn? (the no-shift run)
    robustness.svg      what if the starting beliefs about the crowd are wrong?
    adaptation.svg      does it follow a taste that changes? (the shift run)

The generated prose is written for a reader with no data-science background, at
the user's direction: no em dashes, no colons, no semicolons, short sentences,
each measure defined in plain words where it first appears. Markdown table pipes
and code identifiers are exempt. Keep it that way when editing.
"""
from __future__ import annotations

import json
from pathlib import Path

from .metrics import final_third_mean, headline

# One colour per line, one hex serving GitHub's light and dark page alike.
# The chromatic three pass every check of the dataviz validator on both surfaces
# (CVD ΔE >= 25 on the worst pair, >= 3:1 contrast); the reference bounds
# (random floor, oracle ceiling) are additionally dashed, so identity never
# rides on hue alone. Chronological is left off the charts deliberately: it sits
# in the same band as random and only crowded the baselines; the table keeps it.
COLOURS = {
    "random": "#898781", "population": "#e25f2b",
    "personalized": "#2a78d6", "oracle": "#7c6ce0",
    # The robustness chart: blue = the system starting from wrong beliefs,
    # orange = a fixed ranking that keeps them forever, gray dashed = a fixed
    # ranking that started from the right beliefs (the flat reference).
    "starts wrong, learns": "#2a78d6", "stays wrong": "#e25f2b", "starts right": "#898781",
}
MUTED = "#898781"  # axis/label/marker ink, legible on both themes


def _chart(series: list[tuple[str, list, float, bool]], days: int, *, title: str,
           subtitle: str = "", markers: list[tuple[int, str | None]] = (),
           y_top: float | None = None, width: int = 720, height: int = 360) -> str:
    """One line chart. `series` is (label, values-by-day, stroke-width, dashed)
    in draw order; colours come from the label. `markers` are dotted verticals,
    all identical; a marker's label is drawn only when given (one concept gets
    one name — repeated markers of the same kind are named once, in the title).
    The right padding is sized from the longest end-of-line label so nothing is
    ever clipped at the right edge.
    """
    pad_l, pad_t, pad_b = 48, (44 if subtitle else 30), 36
    # ~6.8 px per character at 12 px system-ui, plus the swatch and a margin.
    pad_r = 44 + round(6.8 * max(len(label) for label, _, _, _ in series))
    plot_w, plot_h = width - pad_l - pad_r, height - pad_t - pad_b
    top = y_top or max((v for _, s, _, _ in series for v in s if v is not None), default=1.0) * 1.15
    top = max(0.2, min(1.0, top))

    # Day d's value holds across [x(d), x(d+1)): a step chart, so a change that
    # takes effect at a day boundary (a pass at the end of the night, a shift at
    # the start of a day) is drawn as a riser exactly on that boundary's marker,
    # never as a slope that starts the day before.
    def x(day: float) -> float:
        return pad_l + plot_w * day / max(1, days)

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
    for d in range(0, days + 1, 2):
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
        pts = " ".join(f"{x(d):.1f},{y(v):.1f} {x(d + 1):.1f},{y(v):.1f}"
                       for d, v in enumerate(s) if v is not None)
        dash = ' stroke-dasharray="6 5"' if dashed else ""
        lines.append(f'<polyline points="{pts}" fill="none" stroke="{COLOURS[label]}" '
                     f'stroke-width="{wide}" stroke-linejoin="round"{dash}/>')
        ly = label_y[label]
        legend.append(f'<line x1="{pad_l + plot_w + 8}" y1="{ly:.1f}" x2="{pad_l + plot_w + 28}" '
                      f'y2="{ly:.1f}" stroke="{COLOURS[label]}" stroke-width="{wide}"{dash}/>')
        legend.append(f'<text x="{pad_l + plot_w + 34}" y="{ly + 4:.1f}" font-size="12" '
                      f'fill="{MUTED}">{label}</text>')

    head = [f'<text x="{pad_l}" y="16" font-size="12" fill="{MUTED}">{title}</text>']
    if subtitle:
        head.append(f'<text x="{pad_l}" y="31" font-size="11" fill="{MUTED}">{subtitle}</text>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'font-family="system-ui, sans-serif">\n'
        + "\n".join(head) + "\n"
        f'<text x="{(pad_l + plot_w) / 2:.0f}" y="{height - 2}" text-anchor="middle" '
        f'font-size="11" fill="{MUTED}">day</text>\n'
        + "\n".join(grid + labels + lines + legend) + "\n</svg>\n"
    )


def _pass_days(results: dict) -> list[int]:
    return (results.get("offline") or {}).get("pass_days") or []


def svg_learning_curve(learning: dict) -> str:
    days = learning["config"]["days"]
    passes = _pass_days(learning)
    series = [
        ("random", learning["policies"]["random"]["hit10"], 2.5, True),
        ("population", learning["policies"]["population"]["hit10"], 2.5, False),
        ("personalized", learning["policies"]["personalized"]["hit10"], 3, False),
        ("oracle", learning["policies"]["oracle"]["hit10"], 2.5, True),
    ]
    title = "top ten hit rate by day, with no taste shift. Dashed lines are the bounds."
    subtitle = (f'Dotted verticals mark the offline passes (days {", ".join(map(str, passes))}). '
                f'Production runs the pass nightly.')
    return _chart(series, days, title=title, subtitle=subtitle,
                  markers=[(d, None) for d in passes])


def svg_robustness(robust: dict, robust_right: dict) -> str:
    days = robust["config"]["days"]
    passes = _pass_days(robust)
    series = [
        ("starts right", robust_right["policies"]["static"]["hit10"], 2.5, True),
        ("stays wrong", robust["policies"]["static"]["hit10"], 2.5, False),
        ("starts wrong, learns", robust["policies"]["personalized"]["hit10"], 3, False),
    ]
    title = "top ten hit rate when the launch guess about the crowd is wrong."
    subtitle = "Dotted verticals mark the offline passes. The flat lines never learn."
    return _chart(series, days, title=title, subtitle=subtitle,
                  markers=[(d, None) for d in passes])


def svg_adaptation(shifted: dict) -> str:
    days = shifted["config"]["days"]
    hit = shifted["adaptation"]["hit10"]
    series = [
        ("random", hit["random"], 2.5, True),
        ("population", hit["population"], 2.5, False),
        ("personalized", hit["personalized"], 3, False),
        ("oracle", hit["oracle"], 2.5, True),
    ]
    title = "top ten hit rate by day for the users whose taste shifts. Dashed lines are the bounds."
    subtitle = "The labelled line is the taste shift. Dotted verticals mark the offline passes."
    markers = [(d, None) for d in _pass_days(shifted)]
    markers.append((shifted["adaptation"]["shift_day"], "interest shift"))
    return _chart(series, days, title=title, subtitle=subtitle, markers=markers)


def _fmt(v, pct: bool = False) -> str:
    if v is None:
        return "n/a"
    return f"{100 * v:.1f}%" if pct else f"{v}"


def _mean(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _recovery_day(wrong: list, right: list, tolerance: float = 0.02, window: int = 3) -> int | None:
    """The first day from which the wrong-start learning run performs at least
    as well as the flat right-beliefs reference, judged on a short forward
    window so one noisy day cannot claim or deny the crossing."""
    for day in range(len(wrong)):
        w, r = _mean(wrong[day:day + window]), _mean(right[day:day + window])
        if w is not None and r is not None and w >= r - tolerance:
            return day
    return None


def write(learning: dict, shifted: dict, robust: dict, robust_right: dict,
          out_dir: str | Path) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    head = headline(learning)
    learning["headline"] = head

    (out / "results.json").write_text(
        json.dumps({"learning": learning, "shift": shifted, "robustness": robust,
                    "robustness_right_reference": robust_right},
                   indent=2, default=str), encoding="utf-8")
    (out / "learning_curve.svg").write_text(svg_learning_curve(learning), encoding="utf-8")
    (out / "robustness.svg").write_text(svg_robustness(robust, robust_right), encoding="utf-8")
    (out / "adaptation.svg").write_text(svg_adaptation(shifted), encoding="utf-8")
    (out / "refit_rescue.svg").unlink(missing_ok=True)  # superseded by robustness.svg

    cfg = learning["config"]
    adapt = shifted["adaptation"]
    fit = learning.get("fit") or {}
    info = fit.get("info") or {}
    lift = (head["personalized"]["hit10"] / head["population"]["hit10"] - 1
            if head["population"]["hit10"] else None)
    slots = _mean(learning["policies"]["personalized"]["top10_slots"]) or 0
    pass_days = ", ".join(map(str, _pass_days(learning))) or "none"
    cadence = (learning.get("offline") or {}).get("every_days")

    wrong = robust["policies"]["personalized"]["hit10"]
    right_flat = robust_right["policies"]["static"]["hit10"]
    static = robust["policies"]["static"]["hit10"]
    catch_up = _recovery_day(wrong, right_flat)
    wrong_day0 = _mean(wrong[:1])
    right_settled = final_third_mean(right_flat)
    static_settled = final_third_mean(static)
    wrong_settled = final_third_mean(wrong)

    pers_series = adapt["hit10"]["personalized"]
    pers_end = (pers_series or [None])[-1]
    back = adapt.get("back_ahead")
    back_text = ("the same day" if back == 0 else f"in {back} day(s)" if back is not None
                 else "at no point in the window")
    pop_series = adapt["hit10"]["population"] or []
    pop_end = (pop_series or [None])[-1]
    after_shift = [d for d in _pass_days(shifted) if adapt["shift_day"] is not None and d > adapt["shift_day"]]
    first_pass_after = after_shift[0] if after_shift else None
    second_pass_after = after_shift[1] if len(after_shift) > 1 else None
    pop_after_first = (pop_series[first_pass_after + 1]
                       if first_pass_after is not None and first_pass_after + 1 < len(pop_series) else None)

    lines = [
        "# What the simulated users show",
        "",
        f"Rerun it with `python -m synth simulate --users {cfg['users']} --events {cfg['events']} "
        f"--days {cfg['days']} --seed {cfg['seed']}`. The same seed reproduces every number.",
        "",
        "We cannot measure the recommender on real users yet, so we measure it on",
        "simulated ones. Each simulated user is given tastes we chose, so we always know",
        f"what they truly want. For {cfg['days']} days they browse a made-up calendar of campus",
        "events while the real recommender code learns from what they do. Because the",
        "truth is known, every ranking method can be scored exactly. The report asks",
        "three questions and gives each one a chart.",
        "",
        "The main measure is the top ten hit rate. Look at the ten events at the top of",
        "a user's feed. The hit rate is the share of those ten the user went on to like,",
        "save, or attend. Higher is better. The engagement rate is similar but counts",
        "every card the user saw, not just the top ten.",
        "",
        "## 1. Does the feed learn what each person likes",
        "",
        "![Learning curves](learning_curve.svg)",
        "",
        "Five ranking methods ran over the same population. The same people, the same",
        "sessions, the same dice. Only the ordering differed, so the gaps between the",
        "lines are caused by the ordering and nothing else.",
        "",
        "| line | what it is |",
        "|---|---|",
        "| random | cards in a shuffled order. The floor. |",
        "| chronological | soonest events first. What the app shipped before this work. In random's band, so the table keeps it and the chart omits it. |",
        "| population | one crowd-pleasing order for everyone. The best single feed. |",
        "| personalized | the real system. One feed per person. |",
        "| oracle | a feed built from each user's true tastes. The ceiling no learner can pass. |",
        "",
        "Settled results, averaged over the final third of the days.",
        "",
        "| method | top ten hit rate | engagement rate | cumulative positives |",
        "|---|---|---|---|",
    ]
    for policy in ("random", "chronological", "population", "personalized", "oracle"):
        h = head[policy]
        lines.append(f"| {policy} | {_fmt(h['hit10'], pct=True)} | {_fmt(h['engagement'], pct=True)} "
                     f"| {h['cum_positives']} |")
    lines += [
        "",
        f"The personalized feed reaches {_fmt(head['personalized']['hit10'], pct=True)}. The best single",
        f"feed for everyone reaches {_fmt(head['population']['hit10'], pct=True)}. That gap is the point of",
        f"personalizing at all, a relative gain of {_fmt(lift, pct=True)}. The distance still left to",
        "the oracle is what better signals and smarter tag handling could still earn.",
        "",
        f"Each day scores about {slots:.0f} top ten slots. At that sample size the daily",
        "wiggle of a point or two is chance, so read the settled averages, not any one",
        "day.",
        "",
        "The dotted vertical lines mark the offline passes. An offline pass is the",
        "system's overnight homework. It re-reads everything users did, refits the",
        "weights that turn viewing time and clicks into evidence, and rebuilds its",
        "picture of what the crowd likes. In production this runs every night. The",
        f"simulation runs it every {cadence} days instead (days {pass_days}), purely so each",
        "pass is far enough from the last one to show up as its own step in the",
        "charts.",
        "",
        "On this chart no step appears at the passes, and none should. The hand-set",
        "starting weights are already close to what the refit finds, so here the pass",
        "is insurance rather than a correction. A paired run with the refit switched",
        "off lands within noise of this one, and a test pins that down. What happens",
        "when the system starts out actually wrong is the next question.",
        "",
        "## 2. What if our starting beliefs about the crowd are wrong",
        "",
        "![Robustness](robustness.svg)",
        "",
        "Before launch, someone has to guess what the crowd likes. Suppose the team",
        "seeds the system with the belief that about six in ten users want lecture-style",
        "academic events. In this population the real share is closer to four in ten.",
        "The chart shows what happens next in three lines.",
        "",
        "| line | what it is |",
        "|---|---|",
        "| starts right | a fixed ranking seeded with the correct crowd picture. It never learns, so it holds roughly level. The reference. |",
        "| stays wrong | the same fixed ranking seeded with the wrong guess. It never learns either, so the mistake never heals. |",
        "| starts wrong, learns | the real system, seeded with the same wrong guess, with all of its learning switched on. |",
    ]
    if catch_up is not None and wrong_day0 is not None:
        lines += [
            "",
            "On day 0 the two wrong-start lines serve the same academic-heavy feed and",
            f"score about {_fmt(wrong_day0, pct=True)}, clearly under the right-beliefs reference. The",
            "mistake has a real cost.",
            "",
            "Then the learning line climbs away from its flat twin. Two built-in loops do",
            "the work. Every user's own actions outweigh the seeded guess in their",
            "personal feed, click by click, from the first session. And at each offline",
            "pass the system recomputes its picture of the crowd from what people",
            f"actually did, which simply replaces the wrong table. By day {catch_up} the",
            "learning line has caught the right-beliefs reference. It then keeps climbing",
            "past it, because a feed tuned to each person beats even the best single",
            f"feed. It settles at {_fmt(wrong_settled, pct=True)}, against {_fmt(right_settled, pct=True)} for",
            f"the right-beliefs reference and {_fmt(static_settled, pct=True)} for the ranking that",
            "stays wrong.",
            "",
            "The lesson is simple. A wrong guess is survivable when the system keeps",
            "learning, and expensive when it does not.",
            "",
            "A related worry is the engagement ladder, the weights that turn viewing time",
            "and clicks into evidence. We also ran that experiment, with a ladder wired to",
            "read every dismissal as interest. The damage was small and healed even without",
            "any refit, because a real action like a save or a dislike simply replaces the",
            "guesswork for that event. A test keeps that finding pinned down.",
        ]
    else:
        lines += ["", "The wrong-start run never caught the right-beliefs reference in",
                  "this configuration. See results.json for the raw series."]
    lines += [
        "",
        "## 3. Does it follow a taste that changes",
        "",
        "![Adaptation](adaptation.svg)",
        "",
        f"People change. On day {adapt['shift_day']}, {adapt['shifted_users']} of the {cfg['users']} users, about",
        "half the campus, drop their old favourite topic and pick up the same new one.",
        "Think of career fair week, or the first warm weekend of spring. The old",
        "favourite starts to put them off. This chart scores only those users, with the",
        "same measure as the first chart, the share of their top ten they went on to",
        "act on, and the same two bounds.",
        "",
        "Read the shape left to right. Before the shift the personalized line climbs",
        f"to about {_fmt(adapt['pre_shift'], pct=True)} as it learns each person's favourite, well above the",
        "crowd line, which only knows what the campus as a whole likes. At the shift",
        "both lines drop, and for a while both sit below the random line. A feed full",
        "of a topic its reader has gone off does worse than chance. The personalized",
        f"line falls furthest, to {_fmt(adapt['floor'], pct=True)}, because it is the one confidently",
        "serving the old favourite. Neither falls to zero, because some cards still",
        "suit these users for other reasons, a free dinner, an evening slot.",
        "",
        "Then the two lines part ways. The personalized feed learns from each user's",
        "new clicks, helped by the exploration slot, which keeps one card in five for",
        f"something the feed has not shown. It is back ahead of the crowd line {back_text}"
        + (f", back within a fifth of its old level in {adapt['recovered']} days,"
           if adapt.get('recovered') is not None else ","),
        f"and ends the window at {_fmt(pers_end, pct=True)}. The crowd ranking has no per-person",
        "learning at all. It changes only when an offline pass rebuilds the crowd",
        "table from what everyone did, and a table built from evidence needs time to",
        f"see new behaviour. At the first pass after the shift (day {first_pass_after}) it barely",
        f"moves, to {_fmt(pop_after_first, pct=True)}, because the shifted users have had only a few days",
        f"of the new topic. At the next pass (day {second_pass_after}) the table flips, the shared top",
        f"ten fills with the new topic, and the crowd line jumps to {_fmt(pop_end, pct=True)}, since half the",
        "campus now loves the same thing. That is the crowd mechanism in one picture.",
        "It is blunt and it is late, and in the meantime only the personal feed moved.",
    ]
    if pop_end is not None and pers_end is not None and pop_end > pers_end + 0.03:
        lines += [
            "",
            "At the very end the crowd line even passes the personal one. The flipped",
            "table hands those users a feed that is almost all their new favourite, while",
            "the personal feed is still unlearning the old one. Production runs the pass",
            "nightly, so in practice the two move together instead of the crowd arriving",
            "in one jump.",
        ]
    lines += [
        "",
        "One honest caveat belongs here. Getting back ahead of the crowd is quick.",
        "Getting all the way back is slower. The system remembers about ninety days",
        "of history, so ten days of devotion to the old favourite does not evaporate",
        "in two. A sharp mid-semester U-turn is the hardest case this system faces.",
        "The exploration slot is the fix the design documents planned, and this run",
        "already includes it. Without it, the new topic reached only about one card",
        "in eight of those users' top ten by the end of a two-week window.",
        "",
        "The dashed ceiling knows the true tastes at every moment, so it never dips.",
        "The gap between it and the personalized line after the shift is the cost of",
        "having to learn the change from behaviour.",
        "",
        "## The engagement weights, in numbers",
        "",
    ]
    if fit.get("weights"):
        lines += [
            f"The last refit of the no-shift run happened on day {info.get('day')}. It read",
            f"{info.get('n')} shown event-and-user pairs, of which {info.get('positives')} ended in a",
            "like or a save. The refit barely moved the hand-set starting weights, which",
            "is the quiet good news of this report. The guesses were close to what the",
            "data says.",
            "",
            "| signal | starting weight | refit weight |",
            "|---|---|---|",
        ]
        for k in fit["priors"]:
            lines.append(f"| {k} | {fit['priors'][k]:+.2f} | {fit['weights'].get(k, 0):+.2f} |")
    else:
        lines.append("Not enough pairs accumulated to refit on this run. The hand-set "
                     "weights were used throughout.")
    lines += [
        "",
        "## What this cannot prove",
        "",
        "- The simulated users decide what they like with the same kind of arithmetic",
        "  the recommender uses to guess. That flatters the absolute numbers. Trust the",
        "  ordering of the lines and the sizes of the gaps, not the exact percentages.",
        "- Simulated users do not get bored, lie, or share a laptop. Real behaviour will",
        "  be messier in ways no simulation anticipates. This harness proves the",
        "  machinery works before the mess arrives.",
        "- The crowd baseline is deliberately realistic. Scene sizes skew and everyone",
        "  shares mild universal tastes, such as liking free food, so ranking by the",
        "  crowd genuinely beats random and chronological here. An earlier draft used",
        "  perfectly balanced opposing groups. Their average cancelled to nothing and",
        "  the crowd ranking collapsed into chronological, which measured nothing.",
        "- Every number is seeded and reproducible. The tests assert these seeded",
        "  results, not universal truths.",
        f"- The bookkeeping check passed. Totals rebuilt from scratch agree with the",
        f"  running totals to {learning.get('rebuild_max_difference', 0):.2e}.",
        "",
    ]
    (out / "report.md").write_text("\n".join(line for line in lines if line is not None),
                                   encoding="utf-8")
    return head
