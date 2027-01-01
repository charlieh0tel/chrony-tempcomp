# SPDX-License-Identifier: GPL-3.0-or-later
"""offsets_by_day.py, on rows with known answers."""

import numpy as np
import pytest
from estimate_error import MIN_UPDATES
from offsets_by_day import joined, sizes
from room_days import SECONDS_PER_DAY

DAY = 20785


def rows(day: int, count: int, offset: float) -> np.ndarray:
    at = day * SECONDS_PER_DAY + np.arange(count)
    return np.column_stack([at, np.full(count, offset)])


def test_sizes_are_a_day_s_in_ns_without_the_sign() -> None:
    offsets = np.concatenate(
        [rows(DAY, MIN_UPDATES, -60e-9), rows(DAY + 1, MIN_UPDATES, 5e-9)]
    )
    found = sizes(offsets)
    assert list(found) == [DAY, DAY + 1]
    assert np.median(found[DAY]) == pytest.approx(60.0)
    assert np.median(found[DAY + 1]) == pytest.approx(5.0)


def test_a_day_of_too_few_updates_is_left_out() -> None:
    assert not sizes(rows(DAY, MIN_UPDATES - 1, 1e-9))


def test_rows_in_two_archives_count_once_and_in_order() -> None:
    both = rows(DAY, 20, 1e-9)
    found = joined([both[10:], both[:15]])
    assert np.array_equal(found, both)
