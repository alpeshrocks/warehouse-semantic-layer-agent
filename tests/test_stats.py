import pytest

from semlayer.stats import gap_closed, paired


def test_gap_closed_is_a_share_of_the_distance() -> None:
    raw = {f"Q{i}": i < 2 for i in range(20)}
    arm = {f"Q{i}": i < 7 for i in range(20)}
    best = {f"Q{i}": i < 12 for i in range(20)}
    point, low, high = gap_closed(raw, arm, best)
    assert point == pytest.approx(0.5)
    assert low < point < high


def test_paired_counts_and_exact_p() -> None:
    left = {str(i): i < 6 for i in range(10)}
    right = {str(i): False for i in range(10)}
    assert paired(left, right) == (6, 0, 2 * 0.5**6)
    assert paired(left, left) == (0, 0, 1.0)
