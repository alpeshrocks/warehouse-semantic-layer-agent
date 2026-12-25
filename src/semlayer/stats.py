"""Paired statistics over questions. Every arm answers the same questions once."""

import math
import random

Hits = dict[str, bool]


def gap_closed(raw: Hits, arm: Hits, best: Hits, resamples: int = 5000) -> tuple[float, ...]:
    """Share of the distance from raw tables to hand-made views, with a 95% interval.

    Questions are resampled together for all three arms, because a hard question is hard
    for every arm. Resamples in which the two ends do not differ are skipped.
    """
    ids = sorted(raw)

    def share(picked: list[str]) -> float | None:
        low, high = sum(raw[i] for i in picked), sum(best[i] for i in picked)
        return (sum(arm[i] for i in picked) - low) / (high - low) if high > low else None

    rng = random.Random(0)  # noqa: S311 - statistics, not security
    drawn = (share([rng.choice(ids) for _ in ids]) for _ in range(resamples))
    ordered = sorted(d for d in drawn if d is not None)
    point = share(ids)
    assert point is not None
    return point, ordered[int(0.025 * len(ordered))], ordered[int(0.975 * len(ordered))]


def paired(left: Hits, right: Hits) -> tuple[int, int, float]:
    """Questions only one arm got right, and the exact two-sided sign test on them."""
    only_left = sum(left[i] and not right[i] for i in left)
    only_right = sum(right[i] and not left[i] for i in left)
    n, k = only_left + only_right, min(only_left, only_right)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n if n else 1.0
    return only_left, only_right, min(1.0, 2 * tail)
