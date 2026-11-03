"""The choice model: what a user does with a card they were shown.

Everything downstream sees only what this module emits, exactly the signals the
site collects: impressions, continuous dwell, detail opens, link clicks, passes,
and the explicit like / dislike / going. The randomness for a (user, event, day)
triple is seeded independently of the ranking policy, so when two policies show
the same card on the same day the user reacts identically — that is what makes
the policy comparison paired rather than noisy.

Position bias is deliberate and differs by surface, as it will in production:
on the discover grid the chance of even SEEING a card decays with its rank
(scanners skim), on the deck deck cards are consumed strictly in order up to
the session's appetite (swipers see everything they reach, full screen). This
is why the signals log `position` and why the engagement fit uses it as a
covariate: engagement that position explains must not be credited to the event.

Friction also differs by surface: a swipe is cheaper than a click, so explicit
actions fire more readily on deck. That asymmetry is the page's reason to exist.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass
class Reaction:
    dwell_ms: int
    detail: bool = False
    link: bool = False
    passed: bool = False
    explicit: str | None = None  # 'going' | 'interested' | 'disliked' | None


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z)) if z >= 0 else math.exp(z) / (1.0 + math.exp(z))


# The deck's pass window, in seconds of attention, as the frontend defines it.
PASS_MIN_S = 1.0
PASS_MAX_S = 4.0


def sees(rng: random.Random, surface: str, position: int) -> bool:
    """Does the card at this rank even get looked at? the deck: yes (one card fills
    the screen). Discover: skimming decays with depth in the grid."""
    if surface == "deck":
        return True
    return rng.random() < max(0.08, 1.0 / (1.0 + 0.12 * position))


def react(rng: random.Random, affinity: float, traits: dict, surface: str) -> Reaction:
    """One seen card -> signals. `rng` must be the per-(user, event, day) stream."""
    read_speed = traits["read_speed"]

    # Dwell: log-normal, median rising with affinity, scaled by how slowly this
    # person reads; an occasional distraction cuts a dwell short regardless.
    median_s = 3.0 * math.exp(0.45 * max(min(affinity, 4.0), -1.5)) * read_speed
    dwell_s = rng.lognormvariate(math.log(median_s), 0.6)
    if rng.random() < 0.08:
        dwell_s *= 0.15
    r = Reaction(dwell_ms=int(dwell_s * 1000))

    # Deliberate acts, rarer than reading; a sliver of accidental opens keeps
    # the implicit signals honest about their noise.
    r.detail = rng.random() < _sigmoid(0.9 * affinity - 1.8) + 0.02
    if r.detail:
        r.link = rng.random() < _sigmoid(0.8 * affinity - 1.6)

    # Explicit: cheaper on deck (a flick) than on discover (find the button).
    threshold = 1.0 if surface == "deck" else 1.7
    expl = traits["explicitness"]
    if rng.random() < expl * _sigmoid(1.1 * affinity - threshold - 1.2):
        r.explicit = "going"  # the strongest step: an RSVP
    elif rng.random() < expl * _sigmoid(1.2 * affinity - threshold):
        r.explicit = "interested"  # the heart / right swipe
    elif rng.random() < traits["dislike_propensity"] * _sigmoid(-1.2 * affinity - threshold):
        r.explicit = "disliked"  # Not for me / left swipe
    elif surface == "deck" and PASS_MIN_S <= dwell_s <= PASS_MAX_S:
        # A pass is a QUICK look and leave: a full-screen card glanced at for a
        # second or a few and flicked away. A long read with no action is just a
        # dwell, ambiguous at worst and interest at best, and the engagement
        # model's dwell feature reads it. Labelling every unclicked card a pass
        # (as a first draft did) made a lover's twenty-second read count as a
        # strong no and buried every new interest. Scrolling past a tile in a
        # grid is never a pass. Mirrors the frontend's rule exactly.
        r.passed = True
    return r


def left_open_dwell_ms(rng: random.Random) -> int:
    """A session's last card abandoned on screen: 10 to 120 minutes. The signal
    caps and the dwell saturation must make this read as a long look, not love."""
    return rng.randint(10 * 60_000, 120 * 60_000)
