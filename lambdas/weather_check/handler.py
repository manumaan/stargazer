"""Weather signal collector: clear-sky odds and tonight's dark window.

Calls Open-Meteo (no API key required) for hourly cloud cover and today's
sunset/tomorrow's sunrise, then reports whether the sky is expected to be
clear during the dark window (sunset -> next sunrise).
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
REQUEST_TIMEOUT_SECONDS = 8
CLEAR_CLOUD_COVER_THRESHOLD_PCT = float(os.environ.get("CLEAR_CLOUD_COVER_THRESHOLD_PCT", "30"))


def _fetch_forecast(latitude: str, longitude: str, timezone: str) -> dict:
    query = urllib.parse.urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "cloud_cover",
            "daily": "sunset,sunrise",
            "timezone": timezone,
            "forecast_days": 2,
        }
    )
    with urllib.request.urlopen(f"{OPEN_METEO_URL}?{query}", timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        return json.loads(resp.read())


def _dark_window(forecast: dict) -> tuple[datetime, datetime]:
    # daily.sunset[0] is tonight's sunset; daily.sunrise[1] is the sunrise
    # that ends tonight's dark window (sunrise[0] is this morning's, already past).
    sunset = datetime.fromisoformat(forecast["daily"]["sunset"][0])
    sunrise = datetime.fromisoformat(forecast["daily"]["sunrise"][1])
    return sunset, sunrise


def _mean_cloud_cover(forecast: dict, window_start: datetime, window_end: datetime) -> float:
    hourly_times = forecast["hourly"]["time"]
    hourly_cloud_cover = forecast["hourly"]["cloud_cover"]
    values_in_window = [
        cloud_cover
        for time_str, cloud_cover in zip(hourly_times, hourly_cloud_cover)
        if window_start <= datetime.fromisoformat(time_str) <= window_end
    ]
    if not values_in_window:
        return 100.0
    return sum(values_in_window) / len(values_in_window)


def handler(event, context):
    latitude = os.environ["LATITUDE"]
    longitude = os.environ["LONGITUDE"]
    timezone = os.environ["TIMEZONE"]

    forecast = _fetch_forecast(latitude, longitude, timezone)
    window_start, window_end = _dark_window(forecast)
    mean_cloud_cover = _mean_cloud_cover(forecast, window_start, window_end)

    return {
        "clear": mean_cloud_cover < CLEAR_CLOUD_COVER_THRESHOLD_PCT,
        "cloud_cover_pct": round(mean_cloud_cover, 1),
        "dark_window": {
            "start": window_start.strftime("%H:%M"),
            "end": window_end.strftime("%H:%M"),
        },
    }
