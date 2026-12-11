"""Checkpoint weather classification using the assessment's risk and load rules.

Boundary interpretation (the brief's table overlaps at the edges):

* Wind  (mph):   <25 Low | [25,35) Moderate | [35,45) High | [45,55) Severe | >=55 No Travel
* Rain  (in/hr): <0.10 Low | [0.10,0.25) Moderate | [0.25,0.50) High | [0.50,1.00] Severe | >1.00 No Travel
* Snow  (in/hr): <0.5 Low  | [0.5,1.0) Moderate   | [1.0,2.0) High    | [2.0,3.0] Severe   | >3.0 No Travel

A value sitting exactly on a shared boundary goes to the *higher* (safer) band,
except at the rain/snow No Travel edge, where the table explicitly says ">".

Load rules (applied to wind only, they can only raise the level):

* wind >= 55 mph                      -> No Travel for any load
* 45 <= wind < 55 and load > 30,000 lb -> No Travel
* 35 <= wind < 45 and load > 40,000 lb -> Severe

The checkpoint's level is the worst of the (load-adjusted) wind, rain and snow levels.
"""

from __future__ import annotations

from dataclasses import dataclass

from .levels import RiskLevel

WIND_NO_TRAVEL_MPH = 55.0
WIND_SEVERE_MPH = 45.0
WIND_HIGH_MPH = 35.0
WIND_MODERATE_MPH = 25.0

HEAVY_LOAD_LBS = 30_000.0
VERY_HEAVY_LOAD_LBS = 40_000.0


def classify_wind(wind_mph: float) -> RiskLevel:
    if wind_mph >= WIND_NO_TRAVEL_MPH:
        return RiskLevel.NO_TRAVEL
    if wind_mph >= WIND_SEVERE_MPH:
        return RiskLevel.SEVERE
    if wind_mph >= WIND_HIGH_MPH:
        return RiskLevel.HIGH
    if wind_mph >= WIND_MODERATE_MPH:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_wind_with_load(wind_mph: float, load_lbs: float) -> RiskLevel:
    """Wind level after applying the load rules."""
    base = classify_wind(wind_mph)
    if base == RiskLevel.SEVERE and load_lbs > HEAVY_LOAD_LBS:
        return RiskLevel.NO_TRAVEL
    if base == RiskLevel.HIGH and load_lbs > VERY_HEAVY_LOAD_LBS:
        return RiskLevel.SEVERE
    return base


def classify_rain(rain_in_hr: float) -> RiskLevel:
    if rain_in_hr > 1.00:
        return RiskLevel.NO_TRAVEL
    if rain_in_hr >= 0.50:
        return RiskLevel.SEVERE
    if rain_in_hr >= 0.25:
        return RiskLevel.HIGH
    if rain_in_hr >= 0.10:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_snow(snow_in_hr: float) -> RiskLevel:
    if snow_in_hr > 3.0:
        return RiskLevel.NO_TRAVEL
    if snow_in_hr >= 2.0:
        return RiskLevel.SEVERE
    if snow_in_hr >= 1.0:
        return RiskLevel.HIGH
    if snow_in_hr >= 0.5:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


@dataclass(frozen=True)
class Assessment:
    level: RiskLevel
    wind_level: RiskLevel
    rain_level: RiskLevel
    snow_level: RiskLevel
    load_adjusted: bool
    reason: str


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lbs: float) -> Assessment:
    """Classify one checkpoint. Negative or missing readings are treated as zero."""
    wind_mph = max(0.0, wind_mph or 0.0)
    rain_in_hr = max(0.0, rain_in_hr or 0.0)
    snow_in_hr = max(0.0, snow_in_hr or 0.0)

    wind_raw = classify_wind(wind_mph)
    wind = classify_wind_with_load(wind_mph, load_lbs)
    rain = classify_rain(rain_in_hr)
    snow = classify_snow(snow_in_hr)
    level = max(wind, rain, snow)
    load_adjusted = wind != wind_raw

    if level == RiskLevel.LOW:
        reason = "Conditions within safe limits"
    else:
        drivers: list[str] = []
        if wind == level:
            text = f"wind {wind_mph:.0f} mph"
            if load_adjusted:
                text += f" with {load_lbs:,.0f} lb load"
            drivers.append(text)
        if rain == level:
            drivers.append(f"rain {rain_in_hr:.2f} in/hr")
        if snow == level:
            drivers.append(f"snow {snow_in_hr:.2f} in/hr")
        reason = f"{level.label}: " + ", ".join(drivers)

    return Assessment(
        level=level,
        wind_level=wind,
        rain_level=rain,
        snow_level=snow,
        load_adjusted=load_adjusted,
        reason=reason,
    )
