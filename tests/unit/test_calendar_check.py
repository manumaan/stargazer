import json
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

    def _fake_urlopen(*args, **kwargs):
        return _mock_response(next(responses))

    return _fake_urlopen


def _set_common_env(monkeypatch):
    monkeypatch.setenv("TIMEZONE", "America/Los_Angeles")
    monkeypatch.setenv("GOOGLE_OAUTH_SECRET_NAME", "stargazer/google-oauth")
    monkeypatch.setenv("MIN_FREE_BLOCK_MINUTES", "30")


def _stub_secret(module, monkeypatch):
    secret_value = {"SecretString": json.dumps({"client_id": "x", "client_secret": "y", "refresh_token": "z"})}
    monkeypatch.setattr(module._secrets_client, "get_secret_value", lambda **kwargs: secret_value)


@freeze_time("2026-07-17T12:00:00-07:00")
def test_finds_largest_free_gap_in_evening_window(monkeypatch, load_lambda):
    module = load_lambda("calendar_check")
    _set_common_env(monkeypatch)
    _stub_secret(module, monkeypatch)

    token_response = {"access_token": "abc123"}
    freebusy_response = {
        "calendars": {
            "primary": {
                "busy": [
                    {"start": "2026-07-17T19:00:00-07:00", "end": "2026-07-17T20:30:00-07:00"},
                    {"start": "2026-07-17T23:00:00-07:00", "end": "2026-07-18T00:00:00-07:00"},
                ]
            }
        }
    }
    monkeypatch.setattr(
        module.urllib.request, "urlopen", _urlopen_sequence(token_response, freebusy_response)
    )

    result = module.handler({}, None)

    assert result["free_block"] == {"start": "20:30", "end": "23:00"}


@freeze_time("2026-07-17T12:00:00-07:00")
def test_fully_busy_evening_returns_null_free_block(monkeypatch, load_lambda):
    module = load_lambda("calendar_check")
    _set_common_env(monkeypatch)
    _stub_secret(module, monkeypatch)

    token_response = {"access_token": "abc123"}
    freebusy_response = {
        "calendars": {
            "primary": {"busy": [{"start": "2026-07-17T19:00:00-07:00", "end": "2026-07-18T02:00:00-07:00"}]}
        }
    }
    monkeypatch.setattr(
        module.urllib.request, "urlopen", _urlopen_sequence(token_response, freebusy_response)
    )

    result = module.handler({}, None)

    assert result["free_block"] is None


@freeze_time("2026-07-17T12:00:00-07:00")
def test_free_gap_below_minimum_duration_returns_null(monkeypatch, load_lambda):
    module = load_lambda("calendar_check")
    _set_common_env(monkeypatch)
    monkeypatch.setenv("MIN_FREE_BLOCK_MINUTES", "60")
    _stub_secret(module, monkeypatch)

    token_response = {"access_token": "abc123"}
    freebusy_response = {
        "calendars": {
            "primary": {
                "busy": [
                    {"start": "2026-07-17T19:00:00-07:00", "end": "2026-07-17T20:30:00-07:00"},
                    # only a 20-minute gap before the next busy block
                    {"start": "2026-07-17T20:50:00-07:00", "end": "2026-07-18T02:00:00-07:00"},
                ]
            }
        }
    }
    monkeypatch.setattr(
        module.urllib.request, "urlopen", _urlopen_sequence(token_response, freebusy_response)
    )

    result = module.handler({}, None)

    assert result["free_block"] is None
