import json
from contextlib import contextmanager
from unittest.mock import MagicMock


def _fake_forecast_response(cloud_cover_by_hour: dict[str, float]) -> dict:
    hours = sorted(cloud_cover_by_hour)
    return {
        "daily": {
            "sunset": ["2026-07-17T20:52"],
            "sunrise": ["2026-07-17T05:50", "2026-07-18T05:51"],
        },
        "hourly": {
            "time": hours,
            "cloud_cover": [cloud_cover_by_hour[h] for h in hours],
        },
    }


@contextmanager
def _mock_response(payload: dict):
    mock = MagicMock()
    mock.read.return_value = json.dumps(payload).encode()
    mock.__enter__.return_value = mock
    yield mock


def test_clear_sky_within_dark_window(monkeypatch, load_lambda):
    module = load_lambda("weather_check")
    monkeypatch.setenv("LATITUDE", "37.7749")
    monkeypatch.setenv("LONGITUDE", "-122.4194")
    monkeypatch.setenv("TIMEZONE", "America/Los_Angeles")

    forecast = _fake_forecast_response(
        {
            "2026-07-17T20:00": 90,  # before dark window, should be ignored
            "2026-07-17T21:00": 5,
            "2026-07-17T23:00": 10,
            "2026-07-18T02:00": 8,
            "2026-07-18T05:00": 12,
            "2026-07-18T09:00": 95,  # after dark window, should be ignored
        }
    )
    monkeypatch.setattr(module.urllib.request, "urlopen", lambda *a, **k: _mock_response(forecast))

    result = module.handler({}, None)

    assert result["clear"] is True
    assert result["cloud_cover_pct"] < module.CLEAR_CLOUD_COVER_THRESHOLD_PCT
    assert result["dark_window"] == {"start": "20:52", "end": "05:51"}


def test_cloudy_sky_is_not_clear(monkeypatch, load_lambda):
    module = load_lambda("weather_check")
    monkeypatch.setenv("LATITUDE", "37.7749")
    monkeypatch.setenv("LONGITUDE", "-122.4194")
    monkeypatch.setenv("TIMEZONE", "America/Los_Angeles")

    forecast = _fake_forecast_response(
        {
            "2026-07-17T21:00": 85,
            "2026-07-17T23:00": 90,
            "2026-07-18T02:00": 95,
            "2026-07-18T05:00": 80,
        }
    )
    monkeypatch.setattr(module.urllib.request, "urlopen", lambda *a, **k: _mock_response(forecast))

    result = module.handler({}, None)

    assert result["clear"] is False
    assert result["cloud_cover_pct"] >= module.CLEAR_CLOUD_COVER_THRESHOLD_PCT
