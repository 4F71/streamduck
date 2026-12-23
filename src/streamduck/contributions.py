"""Totals, streaks and the yearly map from the GitHub contribution calendar."""

from datetime import date

LEVELS = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}
DAYS = "weeks { contributionDays { date contributionCount contributionLevel } }"
RECENT_DAYS = 30


def past_query(years: list[int]) -> str:
    parts = [
        f'y{int(year)}: contributionsCollection(from: "{int(year)}-01-01T00:00:00Z") '
        f"{{ contributionCalendar {{ {DAYS} }} }}"
        for year in years
    ]
    return f"{{ viewer {{ {' '.join(parts)} }} }}"


def day_counts(calendar: dict) -> dict[str, int]:
    return {
        day["date"]: day["contributionCount"]
        for week in calendar["weeks"]
        for day in week["contributionDays"]
    }


def _run(days: list[str]) -> dict:
    return {"days": len(days), "from": days[0] if days else "", "to": days[-1] if days else ""}


def _streaks(counts: dict[str, int], today: str) -> tuple[dict, dict]:
    """Current and longest streak. An empty today does not break the streak yet."""
    longest: list[str] = []
    current: list[str] = []
    previous = None
    for day in sorted(counts):
        is_next = previous is None or (date.fromisoformat(day) - previous).days == 1
        previous = date.fromisoformat(day)
        if counts[day]:
            current = [*(current if is_next else []), day]
        elif day != today:
            current = []
        if len(current) > len(longest):
            longest = current
    return _run(current), _run(longest)


def to_stats(past: dict[str, int], calendar: dict) -> dict:
    recent = day_counts(calendar)
    today = max(recent, default="")
    # Year queries may also return the remaining days of the year, as zeros.
    counts = {day: count for day, count in {**past, **recent}.items() if day <= today}
    streak, longest = _streaks(counts, today)
    last_days = [recent[day] for day in sorted(recent)[-RECENT_DAYS:]]
    return {
        "total": sum(counts.values()),
        "since": min((day for day, count in counts.items() if count), default=""),
        "today": recent.get(today, 0),
        "average": round(sum(last_days) / len(last_days)) if last_days else 0,
        "streak": streak,
        "longest": longest,
        "year": sum(recent.values()),
        "weeks": [
            [
                {"date": day["date"], "level": LEVELS.get(day["contributionLevel"], 0)}
                for day in week["contributionDays"]
            ]
            for week in calendar["weeks"]
        ],
    }
