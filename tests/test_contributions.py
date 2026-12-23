from datetime import date, timedelta

import pytest

from streamduck.contributions import past_query, to_stats


def calendar(counts, end="2026-03-10"):
    last = date.fromisoformat(end)
    days = [
        {
            "date": (last - timedelta(days=len(counts) - 1 - index)).isoformat(),
            "contributionCount": count,
            "contributionLevel": "FIRST_QUARTILE" if count else "NONE",
        }
        for index, count in enumerate(counts)
    ]
    return {"weeks": [{"contributionDays": days}]}


@pytest.mark.parametrize(
    ("counts", "streak", "longest"),
    [
        ([1, 1, 1, 0, 2, 3], 2, 3),
        ([0, 2, 3, 0], 2, 2),  # Nothing yet today; the streak goes on.
        ([1, 0, 0], 0, 1),
        ([0], 0, 0),
        ([], 0, 0),
    ],
)
def test_current_and_longest_streak(counts, streak, longest):
    stats = to_stats({}, calendar(counts))
    assert (stats["streak"]["days"], stats["longest"]["days"]) == (streak, longest)


def test_past_years_count_towards_total_and_longest_streak():
    past = {"2024-01-01": 1, "2024-01-02": 4, "2024-01-03": 1, "2026-03-31": 0}
    stats = to_stats(past, calendar([5, 0]))
    assert stats["total"] == 11
    assert stats["year"] == 5
    assert stats["since"] == "2024-01-01"
    assert stats["longest"] == {"days": 3, "from": "2024-01-01", "to": "2024-01-03"}


def test_days_with_a_gap_are_not_a_streak():
    assert to_stats({"2025-01-01": 1}, calendar([1]))["streak"]["days"] == 1


def test_year_query_accepts_only_numbers():
    assert "y2025: contributionsCollection" in past_query([2025])
    with pytest.raises(ValueError, match="invalid literal"):
        past_query(['2025") { x }'])
