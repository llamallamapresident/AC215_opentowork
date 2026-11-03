"""Deterministic named RNG streams.

`random.Random(str)` seeds via SHA-512 of the string (CPython's seed version 2),
which is stable across processes and platforms — unlike hash(), which
PYTHONHASHSEED randomizes. Every stream in the simulation is named by what it
decides (schedule, reaction, shuffle, ...) plus the ids it is keyed on, so a
policy only changes the dice it is supposed to change.
"""
from __future__ import annotations

import random


def rng(*parts: object) -> random.Random:
    return random.Random(":".join(str(p) for p in parts))
