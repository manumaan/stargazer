"""Meteor shower peak dates, baked in as a constant per the spec.

Peak dates drift by only a day or two year to year, so this is intentionally
not fetched from an external source or database.
"""

from datetime import date

ACTIVE_WINDOW_DAYS = 3

METEOR_SHOWERS = [
    {"name": "Quadrantids", "peak": "01-03", "zhr": 120, "radiant": "N"},
    {"name": "Lyrids", "peak": "04-22", "zhr": 18, "radiant": "E"},
    {"name": "Eta Aquariids", "peak": "05-06", "zhr": 50, "radiant": "E"},
    {"name": "Perseids", "peak": "08-12", "zhr": 100, "radiant": "NE"},
    {"name": "Orionids", "peak": "10-21", "zhr": 20, "radiant": "E"},
    {"name": "Leonids", "peak": "11-17", "zhr": 15, "radiant": "E"},
    {"name": "Geminids", "peak": "12-14", "zhr": 120, "radiant": "NE"},
    {"name": "Ursids", "peak": "12-22", "zhr": 10, "radiant": "N"},
]


def _closest_occurrence_distance_days(today: date, peak_month_day: str) -> int:
    month, day = (int(part) for part in peak_month_day.split("-"))
    # A peak near a year boundary (e.g. Ursids, Dec 22) is compared against
    # its occurrence in the adjacent years too, so "today" close to Jan 1
    # still measures its true distance from the most recent/nearest peak.
    candidate_dates = [date(today.year + offset, month, day) for offset in (-1, 0, 1)]
    return min(abs((today - candidate).days) for candidate in candidate_dates)


def active_shower(today: date | None = None) -> dict | None:
    """Return the meteor shower closest to peak if any is within the active window, else None."""
    today = today or date.today()

    active_candidates = []
    for shower in METEOR_SHOWERS:
        distance = _closest_occurrence_distance_days(today, shower["peak"])
        if distance <= ACTIVE_WINDOW_DAYS:
            active_candidates.append({**shower, "days_from_peak": distance})

    if not active_candidates:
        return None
    return min(active_candidates, key=lambda shower: shower["days_from_peak"])
