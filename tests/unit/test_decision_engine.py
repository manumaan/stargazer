import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "lambdas" / "decision_engine"))
from meteor_showers import active_shower  # noqa: E402

WEATHER_CLEAR = {"clear": True, "cloud_cover_pct": 5, "dark_window": {"start": "20:52", "end": "05:14"}}
WEATHER_CLOUDY = {"clear": False, "cloud_cover_pct": 90, "dark_window": {"start": "20:52", "end": "05:14"}}
CALENDAR_FREE_OVERLAPPING = {"free_block": {"start": "20:30", "end": "23:00"}}
CALENDAR_FREE_NON_OVERLAPPING = {"free_block": {"start": "10:00", "end": "12:00"}}
CALENDAR_BUSY = {"free_block": None}
SKY_WITH_ISS_PASS = {"iss_pass": {"start": "x", "duration_min": 6}, "planets": [], "moon": None}
SKY_WITH_BRIGHT_PLANET = {"iss_pass": None, "planets": [{"name": "Jupiter", "magnitude": -2.1}], "moon": None}
SKY_WITH_DIM_PLANET_ONLY = {"iss_pass": None, "planets": [{"name": "Mars", "magnitude": -0.5}], "moon": None}
SKY_EMPTY = {"iss_pass": None, "planets": [], "moon": None}


def _event(weather, sky, calendar):
    return {"weather": weather, "sky": sky, "calendar": calendar}


def test_passes_with_clear_sky_free_block_and_iss_pass(load_lambda, monkeypatch):
    module = load_lambda("decision_engine")
    monkeypatch.setattr(module, "active_shower", lambda today: None)

    result = module.handler(_event(WEATHER_CLEAR, SKY_WITH_ISS_PASS, CALENDAR_FREE_OVERLAPPING), None)

    assert result["notify"] is True
    assert result["active_meteor_shower"] is None


def test_skips_when_sky_is_not_clear(load_lambda, monkeypatch):
    module = load_lambda("decision_engine")
    monkeypatch.setattr(module, "active_shower", lambda today: None)

    result = module.handler(_event(WEATHER_CLOUDY, SKY_WITH_ISS_PASS, CALENDAR_FREE_OVERLAPPING), None)

    assert result == {"notify": False}


def test_skips_when_no_free_block(load_lambda, monkeypatch):
    module = load_lambda("decision_engine")
    monkeypatch.setattr(module, "active_shower", lambda today: None)

    result = module.handler(_event(WEATHER_CLEAR, SKY_WITH_ISS_PASS, CALENDAR_BUSY), None)

    assert result == {"notify": False}


def test_skips_when_free_block_does_not_overlap_dark_window(load_lambda, monkeypatch):
    module = load_lambda("decision_engine")
    monkeypatch.setattr(module, "active_shower", lambda today: None)

    result = module.handler(_event(WEATHER_CLEAR, SKY_WITH_ISS_PASS, CALENDAR_FREE_NON_OVERLAPPING), None)

    assert result == {"notify": False}


def test_skips_when_no_notable_sky_event(load_lambda, monkeypatch):
    module = load_lambda("decision_engine")
    monkeypatch.setattr(module, "active_shower", lambda today: None)

    result = module.handler(_event(WEATHER_CLEAR, SKY_EMPTY, CALENDAR_FREE_OVERLAPPING), None)

    assert result == {"notify": False}


def test_dim_planet_alone_is_not_notable(load_lambda, monkeypatch):
    module = load_lambda("decision_engine")
    monkeypatch.setattr(module, "active_shower", lambda today: None)

    result = module.handler(_event(WEATHER_CLEAR, SKY_WITH_DIM_PLANET_ONLY, CALENDAR_FREE_OVERLAPPING), None)

    assert result == {"notify": False}


def test_active_meteor_shower_alone_triggers_pass(load_lambda, monkeypatch):
    module = load_lambda("decision_engine")
    shower = {"name": "Perseids", "peak": "08-12", "zhr": 100, "radiant": "NE", "days_from_peak": 1}
    monkeypatch.setattr(module, "active_shower", lambda today: shower)

    result = module.handler(_event(WEATHER_CLEAR, SKY_EMPTY, CALENDAR_FREE_OVERLAPPING), None)

    assert result["notify"] is True
    assert result["active_meteor_shower"] == shower


def test_perseids_peak_is_active():
    shower = active_shower(date(2026, 8, 12))
    assert shower["name"] == "Perseids"
    assert shower["days_from_peak"] == 0


def test_four_days_after_perseids_peak_is_not_active():
    assert active_shower(date(2026, 8, 16)) is None


def test_ursids_wraparound_far_side_of_new_year_is_not_active():
    # Ursids peak Dec 22; Jan 10 is 19 days past the most recent peak, and
    # far enough from the Quadrantids' Jan 3 peak (7 days) to stay inactive too.
    assert active_shower(date(2027, 1, 10)) is None


def test_ursids_wraparound_near_side_of_new_year_is_active():
    # Dec 24 is 2 days after the Dec 22 peak.
    shower = active_shower(date(2026, 12, 24))
    assert shower["name"] == "Ursids"
    assert shower["days_from_peak"] == 2
