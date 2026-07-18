"""Sky-objects signal collector: ISS passes, bright planets, and the Moon.

Anchored to a fixed "tonight" window (today's date, EVENING_WINDOW_START ->
EVENING_WINDOW_END local time -- same default as Calendar Lambda) rather
than to the invocation time, so a run at any time of day reports on
tonight's sky, not on whatever happens to be overhead right now.

Two independent signal sources, each wrapped in its own try/except: per the
spec, a single flaky signal should degrade to a null field rather than fail
the whole Lambda (Decision Lambda treats a null the same as "nothing
interesting here").

  - ISS pass: Pollux Labs' ISS Pass API (keyless, https://iss-api.polluxlabs.io),
    a modern replacement for Open Notify's iss-pass.json, which returned a
    consistent HTTP 404 during development and appears to be retired. Uses
    real SGP4/TLE orbital propagation and a `visible_only` filter that
    accounts for the satellite being sunlit while the observer is in
    darkness -- so it also gives us altitude/direction, which the old dead
    endpoint never did.
  - Planets + Moon: AstronomyAPI.com's /v2/bodies/positions endpoint
    (Basic Auth, Application ID/Secret in Secrets Manager -- see README).
    Chosen over the earlier VisiblePlanets.dev attempt, which was
    unreachable (TLS handshake succeeded, request itself timed out) during
    development.
"""

import base64
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import boto3

ISS_PASS_API_URL = "https://iss-api.polluxlabs.io/iss-pass"
ASTRONOMY_API_URL = "https://api.astronomyapi.com/api/v2/bodies/positions"
REQUEST_TIMEOUT_SECONDS = 8
COMPASS_POINTS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
NON_PLANET_BODY_IDS = {"sun", "earth", "moon"}

_secrets_client = boto3.client("secretsmanager")


def _azimuth_to_compass(azimuth_deg: float) -> str:
    index = round(azimuth_deg / 45) % 8
    return COMPASS_POINTS[index]


def _tonight_window(timezone_name: str) -> tuple[datetime, datetime]:
    start_hhmm = os.environ.get("EVENING_WINDOW_START", "19:00")
    end_hhmm = os.environ.get("EVENING_WINDOW_END", "02:00")
    tz = ZoneInfo(timezone_name)
    today = datetime.now(tz).date()

    start_hour, start_minute = (int(part) for part in start_hhmm.split(":"))
    end_hour, end_minute = (int(part) for part in end_hhmm.split(":"))

    window_start = datetime(today.year, today.month, today.day, start_hour, start_minute, tzinfo=tz)
    window_end = datetime(today.year, today.month, today.day, end_hour, end_minute, tzinfo=tz)
    if window_end <= window_start:
        window_end += timedelta(days=1)
    return window_start, window_end


def _fetch_iss_pass(latitude: str, longitude: str, window_start: datetime, window_end: datetime) -> dict | None:
    query = urllib.parse.urlencode({"lat": latitude, "lon": longitude, "visible_only": "true"})
    try:
        with urllib.request.urlopen(f"{ISS_PASS_API_URL}?{query}", timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            payload = json.loads(resp.read())
        for candidate in payload.get("passes") or []:
            visible_start = datetime.fromisoformat(candidate["visible_start"])
            if window_start <= visible_start <= window_end:
                return {
                    "start": visible_start.isoformat(),
                    "duration_min": round(candidate["visible_duration_sec"] / 60, 1),
                    "max_altitude": candidate["culmination"]["elevation_deg"],
                    "direction": candidate["rise"]["compass"],
                }
        return None  # no visible pass tonight
    except Exception:
        return None


def _astronomy_api_credentials() -> tuple[str, str]:
    secret_name = os.environ["ASTRONOMY_API_SECRET_NAME"]
    secret_value = _secrets_client.get_secret_value(SecretId=secret_name)
    credentials = json.loads(secret_value["SecretString"])
    return credentials["application_id"], credentials["application_secret"]


def _fetch_bodies_snapshot(latitude: str, longitude: str, at: datetime) -> list[dict]:
    application_id, application_secret = _astronomy_api_credentials()
    basic_auth = base64.b64encode(f"{application_id}:{application_secret}".encode()).decode()
    date_str = at.date().isoformat()
    elevation = os.environ.get("ELEVATION_METERS", "0")

    query = urllib.parse.urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "elevation": elevation,
            "from_date": date_str,
            "to_date": date_str,
            "time": at.strftime("%H:%M:%S"),
        }
    )
    request = urllib.request.Request(
        f"{ASTRONOMY_API_URL}?{query}", headers={"Authorization": f"Basic {basic_auth}"}
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        payload = json.loads(resp.read())

    bodies = []
    for row in payload["data"]["table"]["rows"]:
        cell = row["cells"][0]
        bodies.append(
            {
                "id": row["entry"]["id"],
                "name": row["entry"]["name"],
                "altitude": float(cell["position"]["horizontal"]["altitude"]["degrees"]),
                "azimuth": float(cell["position"]["horizontal"]["azimuth"]["degrees"]),
                "magnitude": cell["extraInfo"].get("magnitude"),
                "phase": cell["extraInfo"].get("phase"),
            }
        )
    return bodies


def _fetch_planets_and_moon(
    latitude: str, longitude: str, window_start: datetime, window_end: datetime
) -> tuple[list[dict], dict | None]:
    try:
        snapshot_start = _fetch_bodies_snapshot(latitude, longitude, window_start)
        try:
            snapshot_end = _fetch_bodies_snapshot(latitude, longitude, window_end)
        except Exception:
            snapshot_end = []
        altitude_end_by_id = {body["id"]: body.get("altitude", -1) for body in snapshot_end}

        planets = []
        moon = None
        for body in snapshot_start:
            body_id = body["id"]
            altitude = body.get("altitude")
            if altitude is None or altitude <= 0:
                continue
            if body_id == "moon":
                phase = body.get("phase") or {}
                fraction = phase.get("fraction")
                moon = {
                    "phase": phase.get("string", "unknown"),
                    "illumination_pct": round(float(fraction) * 100, 1) if fraction is not None else None,
                }
                continue
            if body_id in NON_PLANET_BODY_IDS:
                continue
            magnitude = body.get("magnitude")
            if magnitude is None:
                continue
            planets.append(
                {
                    "name": body["name"],
                    "magnitude": magnitude,
                    "altitude": altitude,
                    "direction": _azimuth_to_compass(body.get("azimuth", 0)),
                    "visible_all_night": altitude_end_by_id.get(body_id, -1) > 0,
                }
            )
        return planets, moon
    except Exception:
        return [], None


def handler(event, context):
    latitude = os.environ["LATITUDE"]
    longitude = os.environ["LONGITUDE"]
    timezone_name = os.environ["TIMEZONE"]

    window_start, window_end = _tonight_window(timezone_name)

    iss_pass = _fetch_iss_pass(latitude, longitude, window_start, window_end)
    planets, moon = _fetch_planets_and_moon(latitude, longitude, window_start, window_end)

    return {
        "iss_pass": iss_pass,
        "planets": planets,
        "moon": moon,
    }
