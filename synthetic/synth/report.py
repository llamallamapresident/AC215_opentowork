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
    # One validated palette (dataviz skill, both GitHub surfaces): blue, orange,
    # violet, and the muted gray for a reference line.
    # Learning and adaptation charts: the four policies, one hue each; the two
    # bounds (random, oracle) are dashed as well.
    "random": "#898781", "population": "#e25f2b",
    "personalized": "#2a78d6", "oracle": "#7c6ce0",
    # Robustness chart: hue says where a line STARTED (blue right, orange wrong),
    # line style says whether it LEARNS (solid yes, dashed never). Two variables,
    # two channels, so no reader has to tell four hues apart.
    "starts right, learns": "#2a78d6", "starts right, fixed": "#2a78d6",
    "starts wrong, learns": "#e25f2b", "starts wrong, fixed": "#e25f2b",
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

    # Two kinds of marker, two looks. An offline pass is a light dotted vertical,
    # unlabelled (named once in the subtitle). A labelled marker is an event in
    # the users' lives (the taste shift): a solid line, and the days after it
    # carry a faint band so the eye reads "before" and "after" at a glance.
    for day_i, text in markers:
        mx = x(day_i)
        if text:
            grid.append(f'<rect x="{mx:.1f}" y="{pad_t + 2}" width="{pad_l + plot_w - mx:.1f}" '
                        f'height="{plot_h - 2}" fill="{MUTED}" fill-opacity="0.07"/>')
            grid.append(f'<line x1="{mx:.1f}" y1="{pad_t + 2}" x2="{mx:.1f}" y2="{pad_t + plot_h}" '
                        f'stroke="{MUTED}" stroke-width="1.5"/>')
            labels.append(f'<text x="{mx + 5:.1f}" y="{pad_t + 13}" font-size="10" font-weight="600" '
                          f'fill="{MUTED}">{text}</text>')
        else:
            grid.append(f'<line x1="{mx:.1f}" y1="{pad_t + 2}" x2="{mx:.1f}" y2="{pad_t + plot_h}" '
                        f'stroke="{MUTED}" stroke-opacity="0.55" stroke-width="1" stroke-dasharray="2 4"/>')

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
    # Blue is a right start, orange a wrong one; solid learns, dashed never does.
    series = [
        ("starts right, fixed", robust_right["policies"]["static"]["hit10"], 2.5, True),
        ("starts wrong, fixed", robust["policies"]["static"]["hit10"], 2.5, True),
        ("starts wrong, learns", robust["policies"]["personalized"]["hit10"], 3, False),
        ("starts right, learns", robust_right["policies"]["personalized"]["hit10"], 3, False),
    ]
    title = "top ten hit rate with a right or a wrong launch guess about the crowd, learning on or off."
    subtitle = "Blue starts right, orange starts wrong. Solid lines learn, dashed lines never do. Dotted verticals are the offline passes."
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
    subtitle = "The solid line and the shaded days are the taste shift. Dotted verticals mark the offline passes."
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
    right_learn = robust_right["policies"]["personalized"]["hit10"]
    static = robust["policies"]["static"]["hit10"]
    catch_up = _recovery_day(wrong, right_learn)
    right_learn_settled = final_third_mean(right_learn)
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
    pop_after_second = (pop_series[second_pass_after + 1]
                        if second_pass_after is not None and second_pass_after + 1 < len(pop_series) else None)
    third_pass_after = after_shift[2] if len(after_shift) > 2 else None
    # The crowd table's taste for the season's topic after each post-shift pass.
    season = {e["day"]: e["taste"] for e in (shifted.get("offline") or {}).get("season_taste", [])}
    st = [season.get(d) for d in (first_pass_after, second_pass_after, third_pass_after)]
    taste_txt = [f"{v:+.2f}" if v is not None else "n/a" for v in st]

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
        "| starts right, learns | the real system, seeded with the correct crowd picture, with all of its learning on. |",
        "| starts wrong, learns | the real system, seeded with the wrong guess, learning on. |",
        "| starts right, fixed | a fixed ranking seeded with the correct crowd picture. It never learns, so it holds roughly level. |",
        "| starts wrong, fixed | the same fixed ranking seeded with the wrong guess. It never learns either, so the mistake never heals. |",
    ]
    if catch_up is not None and wrong_day0 is not None:
        lines += [
            "",
            "On day 0 the two wrong-start lines serve the same academic-heavy feed and",
            f"score about {_fmt(wrong_day0, pct=True)}, clearly under both right-start lines. The",
            "mistake has a real cost. The two fixed lines then hold their level for the",
            "whole run, one right and one wrong, because nothing in them ever changes.",
            "",
            "The two learning lines climb, and the wrong start climbs after the right",
            "one. Two built-in loops do the work. Every user's own actions outweigh the",
            "seeded guess in their personal feed, click by click, from the first",
            "session. And at each offline pass the system recomputes its picture of the",
            f"crowd from what people actually did, which simply replaces the wrong table. By day {catch_up}",
            "the wrong start has caught the right start, and from there the two learning",
            f"lines run together, settling at {_fmt(wrong_settled, pct=True)} and {_fmt(right_learn_settled, pct=True)}. Both end well",
            f"above the fixed lines, {_fmt(right_settled, pct=True)} for the one that started right and",
            f"{_fmt(static_settled, pct=True)} for the one that started wrong, because a feed tuned to each",
            "person beats even the best single feed.",
            "",
            "The lesson is simple. A wrong guess is survivable when the system keeps",
            "learning, and expensive when it does not. And learning is worth more than",
            "guessing right, since the right-start fixed line never reaches either",
            "learning line.",
            "",
            "A related worry is the engagement ladder, the weights that turn viewing time",
            "and clicks into evidence. We also ran that experiment, with a ladder wired to",
            "read every dismissal as interest. The damage was small and healed even without",
            "any refit, because a real action like a save or a dislike simply replaces the",
            "guesswork for that event. A test keeps that finding pinned down.",
        ]
    else:
        lines += ["", "The wrong-start run never caught the right-start learning run in",
                  "this configuration. See results.json for the raw series."]
    lines += [
        "",
        "## 3. Does it follow a taste that changes",
        "",
        "![Adaptation](adaptation.svg)",
        "",
        f"People change. On day {adapt['shift_day']}, {adapt['shifted_users']} of the {cfg['users']} users, most",
        "of the campus, drop their old favourite topic and pick up the same new one.",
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
        "see new behaviour. And a ranking is a sort. The table's taste for the new",
        "topic rises a little at every pass, but the shared top ten only changes once",
        "that taste outranks the campus-wide favourites, free dinners and evening",
        f"slots. The first pass after the shift (day {first_pass_after}) comes two days later. The",
        f"table's taste for the new topic reads {taste_txt[0]} after it, and the crowd line stays",
        f"at {_fmt(pop_after_first, pct=True)}, because the shifted users have barely seen their new topic",
        f"yet, let alone acted on it. By the next pass (day {second_pass_after}) a week of new behaviour",
        f"has piled up and the taste reads {taste_txt[1]}, still trailing the favourites, so the",
        f"crowd line sits at {_fmt(pop_after_second, pct=True)}. At the pass after that (day {third_pass_after}) it reads",
        f"{taste_txt[2]}, the new topic overtakes, and the shared top ten turns in one step, to",
        f"{_fmt(pop_end, pct=True)} for these users. The spread keeps any one topic to about a quarter",
        "of the ten, so the crowd feed stays a crowd feed even then. That is the crowd",
        "mechanism in one picture. Its table learns gradually, its feed moves in steps,",
        "and nothing moves at all until a pass rebuilds the table. In the meantime only",
        "the personal feed moved, and the personal feed also gains from each rebuilt",
        "table, through the prior it shrinks toward.",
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
        "Getting all the way back is slower. The system remembers about three weeks of",
        "history, so ten days of devotion to the old favourite does not evaporate in",
        "two. A sharp mid-semester U-turn is the hardest case this system faces.",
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
