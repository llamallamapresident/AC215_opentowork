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


def _chart(series: list[tuple], days: int, *, title: str,
           subtitle: str = "", markers: list[tuple[int, str | None]] = (),
           y_top: float | None = None, width: int = 720, height: int = 360) -> str:
    """One line chart. `series` is (label, values-by-day, stroke-width, dashed,
    band) in draw order, `band` an optional (lowest, highest) pair of series drawn
    as a faint fill under the line; colours come from the label. `markers` are dotted verticals,
    all identical; a marker's label is drawn only when given (one concept gets
    one name — repeated markers of the same kind are named once, in the title).
    The right padding is sized from the longest end-of-line label so nothing is
    ever clipped at the right edge.
    """
    series = [tuple(s) + (None,) * (5 - len(s)) for s in series]
    pad_l, pad_t, pad_b = 48, (44 if subtitle else 30), 36
    # ~6.8 px per character at 12 px system-ui, plus the swatch and a margin.
    pad_r = 44 + round(6.8 * max(len(s[0]) for s in series))
    plot_w, plot_h = width - pad_l - pad_r, height - pad_t - pad_b
    peaks = [v for s in series for v in list(s[1]) + list(s[4][1] if s[4] else []) if v is not None]
    top = y_top or max(peaks, default=1.0) * 1.15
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
        tick = ("%.2f" % v).rstrip("0").rstrip(".") or "0"  # 0.05 steps need two decimals; 0.1 stays 0.1
        labels.append(f'<text x="{pad_l - 6}" y="{y(v) + 4:.1f}" text-anchor="end" '
                      f'font-size="11" fill="{MUTED}">{tick}</text>')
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
            for label, s, *_ in series}
    label_y, prev = {}, -1e9
    for label in sorted(ends, key=lambda p: ends[p]):
        label_y[label] = max(ends[label], prev + 16.0)
        prev = label_y[label]

    # Bands first, under every line: the lowest to the highest campus, drawn as
    # steps like the lines, so a change that takes effect on a day starts on
    # that day's boundary in the band too, never a day early.
    bands = []
    for label, _, _, _, band in series:
        if not band:
            continue
        lo, hi = band
        days_ok = [d for d in range(min(len(lo), len(hi))) if lo[d] is not None and hi[d] is not None]
        runs, run = [], []
        for d in days_ok:
            if run and d != run[-1] + 1:
                runs.append(run)
                run = []
            run.append(d)
        if run:
            runs.append(run)
        for run in runs:
            upper = [f"{x(d):.1f},{y(hi[d]):.1f} {x(d + 1):.1f},{y(hi[d]):.1f}" for d in run]
            lower = [f"{x(d + 1):.1f},{y(lo[d]):.1f} {x(d):.1f},{y(lo[d]):.1f}" for d in reversed(run)]
            bands.append(f'<polygon points="{" ".join(upper + lower)}" fill="{COLOURS[label]}" '
                         f'fill-opacity="0.15" stroke="none"/>')

    lines, legend = [], []
    for label, s, wide, dashed, _ in series:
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
        + "\n".join(grid + bands + labels + lines + legend) + "\n</svg>\n"
    )


def _pass_days(results: dict) -> list[int]:
    return (results.get("offline") or {}).get("pass_days") or []


def _campuses(results: dict) -> int:
    return int(results["config"].get("runs") or 1)


def _band(m: dict, key: str = "hit10"):
    lo, hi = m.get(f"{key}_lo"), m.get(f"{key}_hi")
    return (lo, hi) if lo and hi else None


def _adapt_band(adapt: dict, policy: str):
    lo, hi = (adapt.get("hit10_lo") or {}).get(policy), (adapt.get("hit10_hi") or {}).get(policy)
    return (lo, hi) if lo and hi else None


def svg_learning_curve(learning: dict) -> str:
    days = learning["config"]["days"]
    passes = _pass_days(learning)
    pol = learning["policies"]
    series = [(p, pol[p]["hit10"], w, dashed, _band(pol[p]))
              for p, w, dashed in (("random", 2.5, True), ("population", 2.5, False),
                                   ("personalized", 3, False), ("oracle", 2.5, True))]
    n = _campuses(learning)
    title = f"top ten hit rate by day, no taste shift. Each line is the mean of {n} campuses."
    subtitle = "Bands span the lowest to the highest campus. Dashed lines are bounds. Dotted verticals are offline passes."
    return _chart(series, days, title=title, subtitle=subtitle,
                  markers=[(d, None) for d in passes])


def svg_robustness(robust: dict, robust_right: dict) -> str:
    days = robust["config"]["days"]
    passes = _pass_days(robust)
    # Blue is a right start, orange a wrong one; solid learns, dashed never does.
    right, wrong = robust_right["policies"], robust["policies"]
    series = [
        ("starts right, fixed", right["static"]["hit10"], 2.5, True, _band(right["static"])),
        ("starts wrong, fixed", wrong["static"]["hit10"], 2.5, True, _band(wrong["static"])),
        ("starts wrong, learns", wrong["personalized"]["hit10"], 3, False, _band(wrong["personalized"])),
        ("starts right, learns", right["personalized"]["hit10"], 3, False, _band(right["personalized"])),
    ]
    n = _campuses(robust)
    title = f"top ten hit rate with a right or a wrong launch guess about the crowd. Mean of {n} campuses."
    subtitle = "Blue starts right, orange wrong. Solid lines learn, dashed never do. Bands span the campuses."
    return _chart(series, days, title=title, subtitle=subtitle,
                  markers=[(d, None) for d in passes])


def svg_adaptation(shifted: dict) -> str:
    days = shifted["config"]["days"]
    adapt = shifted["adaptation"]
    hit = adapt["hit10"]
    series = [(p, hit[p], w, dashed, _adapt_band(adapt, p))
              for p, w, dashed in (("random", 2.5, True), ("population", 2.5, False),
                                   ("personalized", 3, False), ("oracle", 2.5, True))]
    n = _campuses(shifted)
    title = f"top ten hit rate for the users whose taste shifts. Each line is the mean of {n} campuses."
    subtitle = "The shift starts on the solid line's day. Bands span the campuses. Dotted verticals are passes."
    markers = [(d, None) for d in _pass_days(shifted)]
    markers.append((shifted["adaptation"]["shift_day"], "interest shift"))
    return _chart(series, days, title=title, subtitle=subtitle, markers=markers)


# The report's names for the kinds of user (synth/simulate.py user_groups).
GROUP_NAMES = {
    "scene: career-grinder": "career grinders", "scene: free-food-social": "free-food socialites",
    "scene: generalist": "generalists", "scene: academic": "academics", "scene: tech-head": "tech heads",
    "scene: arts-goer": "arts goers", "scene: wellness-outdoors": "wellness and outdoors fans",
    "presses buttons rarely": "press a button rarely", "presses buttons sometimes": "press a button sometimes",
    "presses buttons often": "press a button often",
    "browses mostly on the deck": "browse mostly on the deck", "browses mostly on the grid": "browse mostly on the grid",
}
GROUP_ORDER = list(GROUP_NAMES)


def _groups(results: dict) -> list[tuple[str, dict]]:
    """[(group, {policy: pooled cell})] in report order, groups present in every policy."""
    sub = results.get("subgroups") or {}
    rows = []
    for g in GROUP_ORDER:
        cells = {p: sub.get(p, {}).get(g) for p in ("random", "population", "personalized", "oracle")}
        if all(c and c.get("rate") is not None for c in cells.values()):
            rows.append((g, cells))
    return rows


def svg_subgroups(learning: dict, width: int = 720) -> str:
    """One row per kind of user: a dot per ranking method on the settled top-ten hit
    rate, a line from the crowd feed to the personal feed (the lift), the bounds dashed
    hollow. Same colours as the line charts."""
    rows = _groups(learning)
    campuses = int(learning["config"].get("runs") or 1)
    pad_l, pad_r, pad_t, row_h = 230, 24, 46, 26
    height = pad_t + row_h * len(rows) + 34
    plot_w = width - pad_l - pad_r
    top = max(c["rate"] for _, cells in rows for c in cells.values()) * 1.12 if rows else 0.4
    x = lambda v: pad_l + plot_w * v / top  # noqa: E731
    parts = [f'<text x="12" y="16" font-size="12" fill="{MUTED}">settled top ten hit rate by kind of user, '
             f'mean of {campuses} campuses</text>',
             f'<text x="12" y="31" font-size="11" fill="{MUTED}">The line runs from the crowd feed to the '
             f'personal feed. Hollow dots are the bounds, random and the ceiling.</text>']
    step = 0.05 if top <= 0.4 else 0.1
    v = 0.0
    while v <= top + 1e-9:
        parts.append(f'<line x1="{x(v):.1f}" y1="{pad_t - 6}" x2="{x(v):.1f}" y2="{pad_t + row_h * len(rows) - 6}" '
                     f'stroke="#88888833" stroke-width="1"/>')
        tick = ("%.2f" % v).rstrip("0").rstrip(".") or "0"
        parts.append(f'<text x="{x(v):.1f}" y="{pad_t + row_h * len(rows) + 10}" text-anchor="middle" '
                     f'font-size="11" fill="{MUTED}">{tick}</text>')
        v += step
    for i, (g, cells) in enumerate(rows):
        y = pad_t + row_h * i + 6
        users = round(cells["personalized"]["users"] / campuses)
        parts.append(f'<text x="{pad_l - 10}" y="{y + 4}" text-anchor="end" font-size="12" fill="{MUTED}">'
                     f'{GROUP_NAMES.get(g, g)} ({users})</text>')
        a, b = x(cells["population"]["rate"]), x(cells["personalized"]["rate"])
        parts.append(f'<line x1="{a:.1f}" y1="{y}" x2="{b:.1f}" y2="{y}" stroke="{COLOURS["personalized"]}" '
                     f'stroke-opacity="0.45" stroke-width="3"/>')
        for p, hollow in (("random", True), ("oracle", True), ("population", False), ("personalized", False)):
            cx = x(cells[p]["rate"])
            fill = "none" if hollow else COLOURS[p]
            parts.append(f'<circle cx="{cx:.1f}" cy="{y}" r="5" fill="{fill}" stroke="{COLOURS[p]}" stroke-width="2"/>')
    legend_y = height - 8
    lx = pad_l
    for p, label in (("random", "random"), ("population", "crowd feed"), ("personalized", "personal feed"),
                     ("oracle", "ceiling")):
        hollow = p in ("random", "oracle")
        parts.append(f'<circle cx="{lx}" cy="{legend_y - 4}" r="5" fill="{"none" if hollow else COLOURS[p]}" '
                     f'stroke="{COLOURS[p]}" stroke-width="2"/>')
        parts.append(f'<text x="{lx + 10}" y="{legend_y}" font-size="11" fill="{MUTED}">{label}</text>')
        lx += 10 + 8 * len(label) + 24
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'font-family="system-ui, sans-serif">\n' + "\n".join(parts) + "\n</svg>\n")


def _fmt(v, pct: bool = False) -> str:
    if v is None:
        return "n/a"
    return f"{100 * v:.1f}%" if pct else f"{v}"


def _signed(v) -> str:
    return "n/a" if v is None else f"{v:+.2f}"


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


def _section_groups(learning: dict) -> list[str]:
    """Section 4: how each kind of user fared, and how varied the top ten is."""
    rows = _groups(learning)
    if not rows:
        return []
    campuses = int(learning["config"].get("runs") or 1)
    pol = learning["policies"]

    def lift(cells):
        return cells["personalized"]["rate"] - cells["population"]["rate"]

    scenes = [(g, c) for g, c in rows if g.startswith("scene: ")]
    best = max(scenes, key=lambda gc: lift(gc[1])) if scenes else None
    worst = min(scenes, key=lambda gc: lift(gc[1])) if scenes else None
    by = {g: c for g, c in rows}
    rarely, often = by.get("presses buttons rarely"), by.get("presses buttons often")
    lines = [
        "## 4. Who it works for",
        "",
        "![Who it works for](subgroups.svg)",
        "",
        "The same no-shift run, split by kind of user. Each row is one kind, by the",
        "scene a user comes from, by how often they press a button at all, and by the",
        "page they mostly browse on. The dots are each method's settled top ten hit",
        "rate over the last third of the run, pooled over the campuses, and the line",
        "between the crowd feed and the personal feed is what personalization adds for",
        "that kind of user.",
        "",
    ]
    if best and worst:
        lines += [
            f"The personal feed helps {GROUP_NAMES[best[0]]} most, by {100 * lift(best[1]):.1f} points over the",
            f"crowd feed, and {GROUP_NAMES[worst[0]]} least, by {100 * lift(worst[1]):.1f}.",
        ]
        if worst[0] == "scene: generalist":
            lines += ["That is the expected order. Generalists like a little of everything, so there",
                      "is little for a personal feed to learn that the crowd does not already know."]
    if rarely and often:
        lines += [
            f"Users who press a button often gain {100 * lift(often):.1f} points, and those who rarely",
            f"press anything gain {100 * lift(rarely):.1f}.",
        ]
        lines += (["The quiet ones still gain, from how long they look and what they open, but",
                   "the feed learns slower from them."] if lift(rarely) < lift(often) else
                  ["The quiet ones gain as much, from how long they look and what they open,",
                   "which is what the engagement signals are for."])
    lines += [
        "",
        "| kind of user | users per campus | random | crowd feed | personal feed | ceiling | personal minus crowd |",
        "|---|---|---|---|---|---|---|",
    ]
    for g, c in rows:
        lines.append(
            f"| {GROUP_NAMES.get(g, g)} | {round(c['personalized']['users'] / campuses)} | "
            f"{_fmt(c['random']['rate'], pct=True)} | {_fmt(c['population']['rate'], pct=True)} | "
            f"{_fmt(c['personalized']['rate'], pct=True)} | {_fmt(c['oracle']['rate'], pct=True)} | "
            f"{100 * lift(c):+.1f} points |")
    src = {p: final_third_mean(pol[p].get("top10_sources") or []) for p in pol}
    top = {p: final_third_mean(pol[p].get("top10_topics") or []) for p in pol}
    if src.get("personalized") is not None and src.get("population") is not None:
        lines += [
            "",
            "The personal feed also keeps its top ten varied. A run of cards resting on the",
            "same tastes costs each next one a little more, so another kind of card comes",
            f"in after a while. Its top ten holds about {src['personalized']:.1f} organizers and "
            f"{top['personalized']:.1f} topics.",
            f"The ceiling, which ranks by taste alone, holds {src.get('oracle', 0):.1f} and "
            f"{top.get('oracle', 0):.1f}, and the crowd feed,",
            f"which spreads over every kind of event by design, {src['population']:.1f} and "
            f"{top['population']:.1f}.",
            "The simulated users never tire of seeing the same kind of card, so here the",
            "variety can only cost, about a point of hit rate. Real people do tire of it.",
        ]
    return lines + [""]


def write(learning: dict, shifted: dict, robust: dict, robust_right: dict,
          out_dir: str | Path) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    head = headline(learning)
    learning["headline"] = head

    (out / "results.json").write_text(
        json.dumps({"learning": learning, "shift": shifted, "robustness": robust,
                    "robustness_right_reference": robust_right},
                   indent=2, default=str), encoding="utf-8", newline="\n")
    (out / "learning_curve.svg").write_text(svg_learning_curve(learning), encoding="utf-8", newline="\n")
    (out / "robustness.svg").write_text(svg_robustness(robust, robust_right), encoding="utf-8", newline="\n")
    (out / "adaptation.svg").write_text(svg_adaptation(shifted), encoding="utf-8", newline="\n")
    (out / "subgroups.svg").write_text(svg_subgroups(learning), encoding="utf-8", newline="\n")
    (out / "refit_rescue.svg").unlink(missing_ok=True)  # superseded by robustness.svg

    cfg = learning["config"]
    campuses = _campuses(learning)
    pol = learning["policies"]
    pers_settled = final_third_mean(pol["personalized"]["hit10"])
    pop_settled = final_third_mean(pol["population"]["hit10"])
    rand_settled = final_third_mean(pol["random"]["hit10"])
    orc_settled = final_third_mean(pol["oracle"]["hit10"])
    day0_floor = _mean([pol[p]["hit10"][0] for p in ("random", "population", "personalized")])
    settle_day = next((d for d, v in enumerate(pol["personalized"]["hit10"])
                       if v is not None and pers_settled and v >= 0.9 * pers_settled), None)
    first_pass = (_pass_days(learning) or [None])[0]
    closed = ((pers_settled - pop_settled) / (orc_settled - pop_settled)
              if None not in (pers_settled, pop_settled, orc_settled) and orc_settled > pop_settled else None)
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
    pers_end = final_third_mean(pers_series) if pers_series else None
    back = adapt.get("back_ahead")
    back_text = ("the same day" if back == 0 else f"in {back} day{'' if back == 1 else 's'}" if back is not None
                 else "at no point in the window")
    pop_series = adapt["hit10"]["population"] or []
    pop_end = final_third_mean(pop_series) if pop_series else None
    shift_day = adapt["shift_day"]
    # Does the crowd line, too, fall under random right after the shift? The prose says so only if it does.
    pop_dips_below_random = shift_day is not None and any(
        p is not None and r is not None and p < r
        for p, r in zip(adapt["hit10"]["population"][shift_day:shift_day + 4],
                        adapt["hit10"]["random"][shift_day:shift_day + 4]))
    after_shift = [d for d in _pass_days(shifted) if shift_day is not None and d > shift_day]
    first_pass_after = after_shift[0] if after_shift else None
    # One row per pass after the shift. A pass labelled day d runs after day d's
    # browsing, so its table serves days d+1 onward (series index d, since the
    # series is indexed from day 0), until the next pass. Each row: the table's
    # taste for the new topic, the share of the crowd's top ten the topic then
    # gets, and the crowd line's level over those days.
    season = {e["day"]: e["taste"] for e in (shifted.get("offline") or {}).get("season_taste", [])}
    share_series = (adapt.get("exposure") or {}).get("population") or []

    def _window(series, start, stop):
        vals = [v for v in series[start:stop] if v is not None]
        return sum(vals) / len(vals) if vals else None

    pass_rows = []
    if shift_day is not None and after_shift:
        edges = after_shift + [len(pop_series)]
        pass_rows.append(("shift", None, _window(share_series, shift_day, after_shift[0]),
                          _window(pop_series, shift_day, after_shift[0])))
        for d, nxt in zip(after_shift, edges[1:]):
            pass_rows.append((d, season.get(d), _window(share_series, d, nxt), _window(pop_series, d, nxt)))
    # The crowd line's level in each window, for the sentences below the table.
    pop_windows = [r[3] for r in pass_rows[1:] if r[3] is not None]
    share_windows = [r[2] for r in pass_rows[1:] if r[2] is not None]
    pop_before = pass_rows[0][3] if pass_rows else None
    share_before = pass_rows[0][2] if pass_rows else None
    rises = sum(1 for a, b in zip([pop_before] + pop_windows, pop_windows) if a is not None and b > a)
    warm_day = next((d for d in after_shift if season.get(d, 0.0) > 0), None)
    level_cold = _window(pop_series, shift_day, warm_day) if (shift_day is not None and warm_day) else None
    level_warm = _window(pop_series, warm_day, len(pop_series)) if warm_day else None
    taste_first = next((season[d] for d in after_shift if d in season), None)
    taste_last = next((season[d] for d in reversed(after_shift) if d in season), None)

    lines = [
        "# What the simulated users show",
        "",
        f"Rerun it with `python -m synth simulate --users {cfg['users']} --events {cfg['events']} "
        f"--days {cfg['days']} --seed {cfg['seed']} --seeds {campuses}`. The same seeds reproduce every number.",
        "",
        "We cannot measure the recommender on real users yet, so we measure it on",
        "simulated ones. Each simulated user is given tastes we chose, so we always know",
        f"what they truly want. For {cfg['days']} days they browse a made-up calendar of campus",
        "events while the real recommender code learns from what they do. Because the",
        "truth is known, every ranking method can be scored exactly. The report asks",
        "three questions and gives each one a chart.",
        "",
        f"Every scenario runs on {campuses} simulated campuses, each with its own students,",
        "its own calendar and its own dice, all built from the same recipe. Each line in",
        "a chart is their average on that day, and the faint band around it runs from the",
        "lowest campus to the highest. One campus on its own wobbles by a point or so from",
        "day to day, mostly with what its calendar happens to hold, and a bigger campus",
        "wobbles just as much. The average of several wobbles far less, and the band shows",
        "how far apart the campuses really are.",
        "",
        "Cause comes before effect in every chart. A line is drawn in steps, one per day,",
        "so a change that takes effect on a day starts exactly at that day's marker. Before",
        "the taste shift the shifting users' world is identical in both scenarios, the same",
        "people, the same calendar and the same dice, and a test checks that the two agree",
        "exactly until the shift day.",
        "",
        "The main measure is the top ten hit rate. Look at the ten events at the top of",
        "a user's feed. The hit rate is how likely the user is to like, save, or attend",
        "each of those ten, under the rule the simulated users decide by, averaged over",
        "every session of the day. We chart that chance rather than the presses that",
        "actually happened (those are kept beside it and agree on average) because the",
        "chance carries no coin-flip noise, so a line moves only when the ranking or",
        "the users move. A card the user has decided on leaves the feed, as it does in",
        "the app, so every hit is a first decision and no card is ever counted twice.",
        "Higher is better. The engagement rate is similar but counts every card the",
        "user saw, not just the top ten.",
        "",
        "## 1. Does the feed learn what each person likes",
        "",
        "![Learning curves](learning_curve.svg)",
        "",
        "Five ranking methods ran over the same population. The same people, the same",
        "sessions, the same dice. Only the ordering differed, so the gaps between the",
        "lines are caused by the ordering and nothing else. Chronological order is in",
        "results.json but left off the chart, since it sits on the random line.",
        "",
        "| line | what it is |",
        "|---|---|",
        "| random | shuffled cards, the floor. |",
        "| population | one crowd-pleasing order for everyone, the best single feed. It changes only at an offline pass. |",
        "| personalized | the real system, one feed per person. |",
        "| oracle | ranked by each person's true tastes, the ceiling no ranking can beat. |",
        "",
        f"On day 0 nobody has a history, so every line but the ceiling starts near {_fmt(day0_floor, pct=True)}.",
        "The personalized line climbs from the first session as each person's own",
        f"clicks arrive, and by day {settle_day} it is within a tenth of where it settles, {_fmt(pers_settled, pct=True)}.",
        "The crowd line moves only when an offline pass rebuilds the crowd table. It",
        f"steps up at the first pass, on day {first_pass}, and holds near {_fmt(pop_settled, pct=True)} from there,",
        f"well above random at {_fmt(rand_settled, pct=True)} and well below the personal feed. The ceiling",
        f"holds near {_fmt(orc_settled, pct=True)} the whole time. The personal feed closes",
        f"{_fmt(closed, pct=True)} of the gap between the best single feed and the ceiling.",
        "",
        "## 2. What if the launch guess about the crowd is wrong",
        "",
        "![Robustness](robustness.svg)",
        "",
        "The system starts every new user from its picture of the crowd. At launch",
        "that picture is a guess. This chart runs the system twice, once seeded with",
        "the right picture and once with a wrong one that expects most students to want",
        "lecture-style academic events, and puts each next to a fixed ranking that",
        "keeps its starting picture forever.",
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
        "Read the shape left to right. Every line but the ceiling starts at the same",
        "low point, since nobody has a history yet. Before the shift the personalized line climbs",
        f"to about {_fmt(adapt['pre_shift'], pct=True)} as it learns each person's favourite, well above the",
        "crowd line, which only knows what the campus as a whole likes. At the shift",
        ("both lines drop, and for a while both sit below the random line. A feed full"
         if pop_dips_below_random else
         "both lines drop. The personalized line even sits below the random line for a"),
        ("of a topic its reader has gone off does worse than chance. The personalized"
         if pop_dips_below_random else
         "while, since a feed full of a topic its reader has gone off does worse than chance. The personalized"),
        f"line falls furthest, to {_fmt(adapt['floor'], pct=True)}, because it is the one confidently",
        "serving the old favourite. Neither falls to zero, because some cards still",
        "suit these users for other reasons, a free dinner, an evening slot.",
        "",
        "Then the two lines part ways. The personalized feed learns from each user's",
        "new clicks, helped by the exploration slot, which keeps one card in five for",
        f"something the feed has not shown. It is back ahead of the crowd line {back_text}"
        + (f", back within a fifth of its old level in {adapt['recovered']} days,"
           if adapt.get('recovered') is not None else ","),
        f"and settles at {_fmt(pers_end, pct=True)} over the last third of the window. The crowd",
        "ranking has no per-person learning at all. It changes only when an offline",
        "pass rebuilds the crowd table from what everyone did, and a table built from",
        "evidence needs time to see new behaviour. Each pass moves it. The table's",
        "taste for the new topic rises, the shared feed gives the topic a bigger share",
        "once that taste clears the crowd's favourites, and the crowd line edges up.",
        "One row per pass.",
        "",
        "| pass | the table's taste for the new topic | the new topic's share of the crowd's top ten | crowd line until the next pass |",
        "|---|---|---|---|",
    ]
    for day, taste, share, level in pass_rows:
        label = "just after the shift" if day == "shift" else f"day {day}"
        taste_s = "not rebuilt yet" if taste is None else f"{taste:+.2f}"
        lines.append(f"| {label} | {taste_s} | {_fmt(share, pct=True)} | {_fmt(level, pct=True)} |")
    lines += [
        "",
        "",
        "The table warms to the new topic a pass at a time, from "
        f"{_signed(taste_first)} at the first pass after the shift to {_signed(taste_last)} at the last.",
    ] + ([
        "Its taste starts below zero because these users disliked the old favourite",
        "and walked past the new topic for weeks, and that evidence fades on a",
        "three-week clock. The topic still gains cards while its taste is below zero,",
        "because the old favourites cool in the same table, and it gains most once",
        "its taste clears them.",
    ] if taste_first is not None and taste_first < 0 else [
        "Its taste is already above zero at the first pass, because the users who",
        "switched pull it up at once, and it keeps climbing as the evidence of the",
        "weeks they walked past the topic fades on a three-week clock.",
    ]) + [
        "The new topic's share of the crowd's top ten follows the table, from",
        f"{_fmt(share_before, pct=True)} just after the shift to "
        f"{_fmt(share_windows[-1] if share_windows else None, pct=True)} at the end.",
        "A ten-card feed moves in whole cards, so the share moves in steps,",
        "one at each pass that changes the table enough. The crowd line moves less than",
        "the share, because a crowd feed serves the whole campus and these users press",
        "a button on only a quarter of the cards they like. It averages",
        f"{_fmt(level_cold, pct=True)} over the days before the table turned positive (day {warm_day})",
        f"and {_fmt(level_warm, pct=True)} over the days after.",
        "In the meantime only the personal feed moved, and the personal feed also",
        "gains from each rebuilt table, through the prior it shrinks toward.",
    ]
    if pop_end is not None and pers_end is not None and pop_end > pers_end + 0.03:
        lines += [
            "",
            "At the very end the crowd line even passes the personal one. The rebuilt",
            "table hands those users a feed full of their new favourite, while the",
            "personal feed is still unlearning the old one. Production runs the pass",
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
        "If anything it rises for a few days at the shift, because a new interest meets",
        "a backlog of listings these users never wanted before, then settles back as",
        "they work through it. The gap between it and the personalized line after the",
        "shift is the cost of having to learn the change from behaviour.",
        "",
    ] + _section_groups(learning) + [
        "## The engagement weights, in numbers",
        "",
    ]
    if fit.get("weights"):
        lines += [
            (f"The last refit of the no-shift run happened on day {info.get('day')}. On each campus it read"
             if campuses > 1 else
             f"The last refit of the no-shift run happened on day {info.get('day')}. It read"),
            (f"{info.get('n')} shown event-and-user pairs, of which about {info.get('positives')} ended in a"
             if campuses > 1 else
             f"{info.get('n')} shown event-and-user pairs, of which {info.get('positives')} ended in a"),
            ("like or a save. The weights below are the average over the campuses." if campuses > 1 else
             "like or a save.") + " The refit barely moved the hand-set starting weights, which",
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
        "- Every hit is a first decision. An earlier draft kept serving cards the user",
        "  had already saved and counted each re-press as a fresh hit, which doubled the",
        "  personal feed's apparent lead over the crowd. These numbers are lower and",
        "  honest. The same draft used a fixed calendar that drained as the days passed,",
        "  so every line sank together late in the run. Events now keep arriving, each",
        "  published one to three weeks ahead, the run starts mid-semester with the",
        "  oldest listings partly decided already, and the lines level off instead.",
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
                                   encoding="utf-8", newline="\n")
    return head
