"""Calendar signal collector: is there a free evening block tonight?

Runs in parallel with the weather and sky-objects Lambdas with no shared
state between branches, so it doesn't know the precise sunset/sunrise-based
dark window computed by the Weather Lambda. Instead it scans a configurable
"evening window" (default 19:00 -> 02:00 local) for the largest free gap of
at least MIN_FREE_BLOCK_MINUTES. Decision Lambda intersects this block
against the real dark window before treating the calendar signal as a PASS.

Auth: a Google OAuth refresh token is stored in Secrets Manager (see
scripts/provision_google_oauth.py for the one-time provisioning flow) and
exchanged here for a short-lived access token on every invocation.
"""

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import boto3

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_FREEBUSY_URL = "https://www.googleapis.com/calendar/v3/freeBusy"
REQUEST_TIMEOUT_SECONDS = 8

_secrets_client = boto3.client("secretsmanager")


def _get_oauth_credentials() -> dict:
    secret_name = os.environ["GOOGLE_OAUTH_SECRET_NAME"]
    secret_value = _secrets_client.get_secret_value(SecretId=secret_name)
    return json.loads(secret_value["SecretString"])


def _fetch_access_token(credentials: dict) -> str:
    data = urllib.parse.urlencode(
        {
            "client_id": credentials["client_id"],
            "client_secret": credentials["client_secret"],
            "refresh_token": credentials["refresh_token"],
            "grant_type": "refresh_token",
        }
    ).encode()
    request = urllib.request.Request(GOOGLE_TOKEN_URL, data=data, method="POST")
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        return json.loads(resp.read())["access_token"]


def _evening_window(timezone_name: str) -> tuple[datetime, datetime]:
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


def _fetch_busy_blocks(access_token: str, window_start: datetime, window_end: datetime) -> list[dict]:
    body = json.dumps(
        {
            "timeMin": window_start.isoformat(),
            "timeMax": window_end.isoformat(),
            "items": [{"id": "primary"}],
        }
    ).encode()
    request = urllib.request.Request(
        GOOGLE_FREEBUSY_URL,
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        payload = json.loads(resp.read())
    return payload["calendars"]["primary"].get("busy", [])


def _largest_free_gap(
    window_start: datetime, window_end: datetime, busy_blocks: list[dict]
) -> tuple[datetime, datetime] | None:
    busy_intervals = sorted(
        (datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"])) for b in busy_blocks
    )

    best_gap = None
    cursor = window_start
    for busy_start, busy_end in busy_intervals + [(window_end, window_end)]:
        gap_start, gap_end = cursor, min(busy_start, window_end)
        if gap_end > gap_start and (best_gap is None or (gap_end - gap_start) > (best_gap[1] - best_gap[0])):
            best_gap = (gap_start, gap_end)
        cursor = max(cursor, busy_end)
        if cursor >= window_end:
            break
    return best_gap


def handler(event, context):
    timezone_name = os.environ["TIMEZONE"]
    min_free_block_minutes = int(os.environ.get("MIN_FREE_BLOCK_MINUTES", "30"))

    credentials = _get_oauth_credentials()
    access_token = _fetch_access_token(credentials)

    window_start, window_end = _evening_window(timezone_name)
    busy_blocks = _fetch_busy_blocks(access_token, window_start, window_end)
    free_gap = _largest_free_gap(window_start, window_end, busy_blocks)

    if free_gap is None or (free_gap[1] - free_gap[0]) < timedelta(minutes=min_free_block_minutes):
        return {"free_block": None}

    gap_start, gap_end = free_gap
    return {
        "free_block": {
            "start": gap_start.strftime("%H:%M"),
            "end": gap_end.strftime("%H:%M"),
        }
    }
