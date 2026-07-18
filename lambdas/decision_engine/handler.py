"""Decision Lambda: rule-based filter, no AI. Deliberately conservative --
silence is the default state.

Expects the Step Functions Parallel state's output reshaped (via
ResultSelector, see stargazer_infra/stargazer_stack.py) into:
    {"weather": <WeatherResult>, "sky": <SkyObjectsResult>, "calendar": <CalendarResult>}

The spec's PASS rule is `calendar.free_block is not null`; this
implementation tightens that to "free_block overlaps weather.dark_window",
since the Calendar Lambda scans a generous fixed evening window rather than
the precise sunset/sunrise dark window (the two Lambdas run in parallel with
no shared state -- see lambdas/calendar_check/handler.py for why).
"""

from datetime import date

from meteor_showers import active_shower

BRIGHT_PLANET_MAGNITUDE_THRESHOLD = -1.5


def _minutes_from_noon(hhmm: str) -> int:
    hour, minute = (int(part) for part in hhmm.split(":"))
    total_minutes = hour * 60 + minute
    if total_minutes < 12 * 60:
        total_minutes += 24 * 60  # a time before noon is "later tonight", i.e. tomorrow morning
    return total_minutes - 12 * 60


def _overlaps(range_a: tuple[str, str], range_b: tuple[str, str]) -> bool:
    a_start, a_end = (_minutes_from_noon(t) for t in range_a)
    b_start, b_end = (_minutes_from_noon(t) for t in range_b)
    return max(a_start, b_start) < min(a_end, b_end)


def handler(event, context):
    weather = event["weather"]
    sky = event["sky"]
    calendar = event["calendar"]

    free_block = calendar.get("free_block")
    dark_window = weather.get("dark_window")
    has_qualifying_free_block = bool(
        weather.get("clear")
        and free_block
        and dark_window
        and _overlaps(
            (free_block["start"], free_block["end"]),
            (dark_window["start"], dark_window["end"]),
        )
    )

    meteor_shower = active_shower(date.today())
    bright_planets = [
        planet for planet in sky.get("planets", []) if planet.get("magnitude", 0) < BRIGHT_PLANET_MAGNITUDE_THRESHOLD
    ]
    has_notable_sky_event = bool(sky.get("iss_pass") or bright_planets or meteor_shower)

    if not (has_qualifying_free_block and has_notable_sky_event):
        return {"notify": False}

    return {
        "notify": True,
        "weather": weather,
        "sky": sky,
        "calendar": calendar,
        "active_meteor_shower": meteor_shower,
    }
