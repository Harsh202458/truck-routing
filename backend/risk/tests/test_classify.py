import pytest

from risk.classify import assess, classify_rain, classify_snow, classify_wind, classify_wind_with_load
from risk.levels import RiskLevel as L


@pytest.mark.parametrize(
    "mph,expected",
    [
        (0, L.LOW),
        (24.99, L.LOW),
        (25, L.MODERATE),
        (34.99, L.MODERATE),
        (35, L.HIGH),
        (44.99, L.HIGH),
        (45, L.SEVERE),
        (54.99, L.SEVERE),
        (55, L.NO_TRAVEL),
        (80, L.NO_TRAVEL),
    ],
)
def test_wind_bands(mph, expected):
    assert classify_wind(mph) == expected


@pytest.mark.parametrize(
    "rate,expected",
    [
        (0, L.LOW),
        (0.099, L.LOW),
        (0.10, L.MODERATE),
        (0.249, L.MODERATE),
        (0.25, L.HIGH),
        (0.499, L.HIGH),
        (0.50, L.SEVERE),
        (1.00, L.SEVERE),
        (1.001, L.NO_TRAVEL),
        (2.0, L.NO_TRAVEL),
    ],
)
def test_rain_bands(rate, expected):
    assert classify_rain(rate) == expected


@pytest.mark.parametrize(
    "rate,expected",
    [
        (0, L.LOW),
        (0.49, L.LOW),
        (0.5, L.MODERATE),
        (0.99, L.MODERATE),
        (1.0, L.HIGH),
        (1.99, L.HIGH),
        (2.0, L.SEVERE),
        (3.0, L.SEVERE),
        (3.01, L.NO_TRAVEL),
    ],
)
def test_snow_bands(rate, expected):
    assert classify_snow(rate) == expected


@pytest.mark.parametrize(
    "mph,load,expected",
    [
        # >= 55 mph is No Travel for any load
        (55, 0, L.NO_TRAVEL),
        (60, 1_000, L.NO_TRAVEL),
        # 45-54 mph: No Travel only above 30,000 lb
        (45, 30_000, L.SEVERE),
        (45, 30_001, L.NO_TRAVEL),
        (54.9, 30_001, L.NO_TRAVEL),
        # 35-44 mph: Severe only above 40,000 lb
        (35, 40_000, L.HIGH),
        (35, 40_001, L.SEVERE),
        (44.9, 40_001, L.SEVERE),
        # 35-44 mph between 30k and 40k: unchanged
        (40, 35_000, L.HIGH),
        # Load rules never affect lower wind bands
        (34.9, 80_000, L.MODERATE),
        (10, 80_000, L.LOW),
    ],
)
def test_load_rules(mph, load, expected):
    assert classify_wind_with_load(mph, load) == expected


def test_assess_takes_worst_factor():
    a = assess(wind_mph=10, rain_in_hr=0.3, snow_in_hr=2.5, load_lbs=20_000)
    assert a.level == L.SEVERE
    assert a.snow_level == L.SEVERE
    assert "snow" in a.reason and "rain" not in a.reason


def test_assess_reports_load_adjustment():
    a = assess(wind_mph=40, rain_in_hr=0, snow_in_hr=0, load_lbs=42_000)
    assert a.level == L.SEVERE
    assert a.load_adjusted
    assert "42,000 lb" in a.reason


def test_assess_low_and_bad_inputs():
    a = assess(wind_mph=None, rain_in_hr=-1, snow_in_hr=0, load_lbs=10_000)  # type: ignore[arg-type]
    assert a.level == L.LOW
    assert a.reason == "Conditions within safe limits"


def test_assess_ties_list_every_driver():
    a = assess(wind_mph=36, rain_in_hr=0.3, snow_in_hr=0, load_lbs=10_000)
    assert a.level == L.HIGH
    assert "wind" in a.reason and "rain" in a.reason
