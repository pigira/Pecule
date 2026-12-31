"""Amounts in whole euros, as the Dutch Tax report rounds them."""

import math

# 1920.0000000000002 is 1920: a float residue must not cost a euro.
_RESIDUE = 1e-6


def round_down(value: float) -> int:
    return math.floor(value + _RESIDUE)


def round_up(value: float) -> int:
    return math.ceil(value - _RESIDUE)


def round_nearest(value: float) -> int:
    return round_down(value + 0.5)
