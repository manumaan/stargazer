import json
import urllib.parse
from contextlib import contextmanager
from unittest.mock import MagicMock

from freezegun import freeze_time


@contextmanager
def _mock_response(payload: dict):
    mock = MagicMock()
    mock.read.return_value = json.dumps(payload).encode()
    mock.__enter__.return_value = mock
    yield mock


def _urlopen_sequence(*payloads):
    responses = iter(payloads)
    requested = []

    def _fake_urlopen(request, *args, **kwargs):
        url = request if isinstance(request, str) else request.full_url
        requested.append(url)
        return _mock_response(next(responses))

    _fake_urlopen.requested_urls = requested
    return _fake_urlopen


def _iss_pass(visible_start: str, visible_duration_sec: int, elevation_deg: float, compass: str) -> dict:
    return {
        "rise": {"time": visible_start, "azimuth_deg": 0, "compass": compass},
        "culmination": {"time": visible_start, "elevation_deg": elevation_deg},
        "set": {"time": visible_start, "azimuth_deg": 0, "compass": compass},
        "duration_sec": visible_duration_sec,
        "visible": True,
        "visible_start": visible_start,
        "visible_end": visible_start,
        "visible_duration_sec": visible_duration_sec,
    }


def _iss_pass_response(*passes) -> dict:
    return {"satellite": "ISS (ZARYA)", "passes": list(passes)}


def _astronomy_api_row(body_id: str, name: str, altitude: float, azimuth: float = 90, magnitude=None, phase=None):
    return {
        "entry": {"id": body_id, "name": name},
        "cells": [
            {
                "position": {
                    "horizontal": {
                        "altitude": {"degrees": str(altitude)},
                        "azimuth": {"degrees": str(azimuth)},
                    }
                },
                "extraInfo": {"magnitude": magnitude, "phase": phase},
            }
        ],
    }


def _astronomy_api_response(*rows) -> dict:
    return {"data": {"table": {"rows": list(rows)}}}


def _set_common_env(monkeypatch):
    monkeypatch.setenv("LATITUDE", "37.7749")
    monkeypatch.setenv("LONGITUDE", "-122.4194")
    monkeypatch.setenv("TIMEZONE", "America/Los_Angeles")
    monkeypatch.setenv("ASTRONOMY_API_SECRET_NAME", "stargazer/astronomy-api")


def _stub_astronomy_api_secret(module, monkeypatch):
    secret_value = {
        "SecretString": json.dumps({"application_id": "app-id", "application_secret": "app-secret"})
    }
    monkeypatch.setattr(module._secrets_client, "get_secret_value", lambda **kwargs: secret_value)


# Tonight's window for 2026-07-17 in America/Los_Angeles is
# 2026-07-17T19:00-07:00 -> 2026-07-18T02:00-07:00, i.e.
# 2026-07-18T02:00Z -> 2026-07-18T09:00Z.
IN_WINDOW_VISIBLE_START = "2026-07-18T04:53:25Z"
OUTSIDE_WINDOW_VISIBLE_START = "2026-07-17T20:00:00Z"  # this afternoon, PDT


@freeze_time("2026-07-17T12:00:00-07:00")
def test_parses_iss_pass_and_bright_planet(monkeypatch, load_lambda):
    module = load_lambda("sky_objects_check")
    _set_common_env(monkeypatch)
    _stub_astronomy_api_secret(module, monkeypatch)

    iss_response = _iss_pass_response(_iss_pass(IN_WINDOW_VISIBLE_START, 360, elevation_deg=45.6, compass="NW"))
    bodies_start = _astronomy_api_response(
        _astronomy_api_row("sun", "Sun", altitude=-40, magnitude=-26.7),  # daytime body, excluded
        _astronomy_api_row("jupiter", "Jupiter", altitude=38, azimuth=90, magnitude=-2.1),
        _astronomy_api_row("mercury", "Mercury", altitude=-5, azimuth=45, magnitude=1.0),  # below horizon
        _astronomy_api_row(
            "moon", "Moon", altitude=20, azimuth=180, phase={"string": "Waning Gibbous", "fraction": "0.78"}
        ),
    )
    bodies_end = _astronomy_api_response(_astronomy_api_row("jupiter", "Jupiter", altitude=41, azimuth=120))

    monkeypatch.setattr(
        module.urllib.request, "urlopen", _urlopen_sequence(iss_response, bodies_start, bodies_end)
    )

    result = module.handler({}, None)

    assert result["iss_pass"]["duration_min"] == 6.0
    assert result["iss_pass"]["max_altitude"] == 45.6
    assert result["iss_pass"]["direction"] == "NW"
    assert result["moon"] == {"phase": "Waning Gibbous", "illumination_pct": 78.0}
    assert len(result["planets"]) == 1
    jupiter = result["planets"][0]
    assert jupiter["name"] == "Jupiter"
    assert jupiter["direction"] == "E"
    assert jupiter["visible_all_night"] is True


@freeze_time("2026-07-17T12:00:00-07:00")
def test_iss_pass_outside_tonight_window_is_skipped(monkeypatch, load_lambda):
    module = load_lambda("sky_objects_check")
    _set_common_env(monkeypatch)
    _stub_astronomy_api_secret(module, monkeypatch)

    iss_response = _iss_pass_response(
        _iss_pass(OUTSIDE_WINDOW_VISIBLE_START, 300, elevation_deg=12.0, compass="N"),
        _iss_pass(IN_WINDOW_VISIBLE_START, 360, elevation_deg=45.6, compass="NW"),
    )
    empty_bodies = _astronomy_api_response()
    monkeypatch.setattr(
        module.urllib.request, "urlopen", _urlopen_sequence(iss_response, empty_bodies, empty_bodies)
    )

    result = module.handler({}, None)

    assert result["iss_pass"]["duration_min"] == 6.0


@freeze_time("2026-07-17T12:00:00-07:00")
def test_no_pass_within_tonight_window_returns_null(monkeypatch, load_lambda):
    module = load_lambda("sky_objects_check")
    _set_common_env(monkeypatch)
    _stub_astronomy_api_secret(module, monkeypatch)

    iss_response = _iss_pass_response(_iss_pass(OUTSIDE_WINDOW_VISIBLE_START, 300, elevation_deg=12.0, compass="N"))
    empty_bodies = _astronomy_api_response()
    monkeypatch.setattr(
        module.urllib.request, "urlopen", _urlopen_sequence(iss_response, empty_bodies, empty_bodies)
    )

    result = module.handler({}, None)

    assert result["iss_pass"] is None


def test_iss_pass_api_failure_degrades_to_null_without_breaking_planets(monkeypatch, load_lambda):
    module = load_lambda("sky_objects_check")
    _set_common_env(monkeypatch)
    _stub_astronomy_api_secret(module, monkeypatch)

    calls = {"n": 0}

    def _fake_urlopen(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("iss-api.polluxlabs.io is down")
        return _mock_response(_astronomy_api_response())

    monkeypatch.setattr(module.urllib.request, "urlopen", _fake_urlopen)

    result = module.handler({}, None)

    assert result["iss_pass"] is None
    assert result["planets"] == []


def test_astronomy_api_failure_degrades_gracefully(monkeypatch, load_lambda):
    module = load_lambda("sky_objects_check")
    _set_common_env(monkeypatch)
    _stub_astronomy_api_secret(module, monkeypatch)

    calls = {"n": 0}

    def _fake_urlopen(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return _mock_response(_iss_pass_response())
        raise TimeoutError("astronomyapi is down")

    monkeypatch.setattr(module.urllib.request, "urlopen", _fake_urlopen)

    result = module.handler({}, None)

    assert result["planets"] == []
    assert result["moon"] is None


def test_planet_query_time_is_anchored_to_tonight_regardless_of_invocation_time(monkeypatch, load_lambda):
    """The whole point of this fix: a noon run and an evening run on the same
    calendar day must query the same fixed tonight-window timestamps, not
    whatever "now" happens to be when the Lambda executes."""
    module = load_lambda("sky_objects_check")
    _set_common_env(monkeypatch)
    _stub_astronomy_api_secret(module, monkeypatch)

    empty_iss = _iss_pass_response()
    empty_bodies = _astronomy_api_response()

    def _times_queried_for_frozen_clock(frozen_at: str) -> list[str]:
        with freeze_time(frozen_at):
            fake_urlopen = _urlopen_sequence(empty_iss, empty_bodies, empty_bodies)
            monkeypatch.setattr(module.urllib.request, "urlopen", fake_urlopen)
            module.handler({}, None)
            times = []
            for url in fake_urlopen.requested_urls[1:]:
                params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
                times.append((params.get("from_date", [None])[0], params.get("time", [None])[0]))
            return times

    noon_run_times = _times_queried_for_frozen_clock("2026-07-17T12:00:00-07:00")
    evening_run_times = _times_queried_for_frozen_clock("2026-07-17T21:30:00-07:00")

    assert noon_run_times == evening_run_times
    assert noon_run_times == [("2026-07-17", "19:00:00"), ("2026-07-18", "02:00:00")]
