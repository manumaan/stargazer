"""Shared JSON-shape type hints for the stargazing agent's Step Functions payloads.

Not imported at runtime by the deployed Lambda handlers (each handler ships as
its own standalone zip asset with no shared layer) — this module exists so
tests and editors can check payloads against the shapes defined in the spec.
"""

from typing import Literal, TypedDict


class DarkWindow(TypedDict):
    start: str  # "HH:MM", local time
    end: str  # "HH:MM", local time, may roll past midnight


class WeatherResult(TypedDict):
    clear: bool
    cloud_cover_pct: float
    dark_window: DarkWindow


class IssPass(TypedDict):
    start: str  # ISO 8601 timestamp, visible-portion start
    duration_min: float
    max_altitude: float  # culmination elevation, degrees
    direction: str  # compass point at rise


class Planet(TypedDict):
    name: str
    magnitude: float
    altitude: float
    direction: str
    visible_all_night: bool


class Moon(TypedDict):
    phase: str
    illumination_pct: float


class SkyObjectsResult(TypedDict):
    iss_pass: IssPass | None
    planets: list[Planet]
    moon: Moon | None


class FreeBlock(TypedDict):
    start: str
    end: str


class CalendarResult(TypedDict):
    free_block: FreeBlock | None


class MeteorShower(TypedDict):
    name: str
    peak: str  # "MM-DD"
    zhr: int
    radiant: str
    days_from_peak: int


class DecisionPass(TypedDict):
    notify: Literal[True]
    weather: WeatherResult
    sky: SkyObjectsResult
    calendar: CalendarResult
    active_meteor_shower: MeteorShower | None


class DecisionSkip(TypedDict):
    notify: Literal[False]
