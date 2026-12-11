"""Request validation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from rest_framework import serializers

from weather.open_meteo import parse_supplied

MAX_LOAD_LBS = 80_000
# Open-Meteo forecasts ~16 days ahead; keep room for a long drive plus the 48 h heatmap.
MAX_DAYS_AHEAD = 10
PAST_GRACE = timedelta(hours=1)
HEATMAP_PAST_GRACE = timedelta(hours=3)


class PlaceSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=200, trim_whitespace=True)
    lat = serializers.FloatField(min_value=-90, max_value=90, required=False, allow_null=True)
    lon = serializers.FloatField(min_value=-180, max_value=180, required=False, allow_null=True)

    def validate(self, attrs):
        has_lat, has_lon = attrs.get("lat") is not None, attrs.get("lon") is not None
        if has_lat != has_lon:
            raise serializers.ValidationError("Provide both lat and lon, or neither.")
        return attrs


def validate_departure_time(value: datetime, past_grace: timedelta = PAST_GRACE) -> datetime:
    now = datetime.now(UTC)
    value = value.astimezone(UTC)
    if value < now - past_grace:
        raise serializers.ValidationError("Departure time is in the past.")
    if value > now + timedelta(days=MAX_DAYS_AHEAD):
        raise serializers.ValidationError(
            f"Departure must be within the next {MAX_DAYS_AHEAD} days (the weather forecast horizon)."
        )
    return value


class SuppliedWeatherField(serializers.ListField):
    """Weather the browser fetched after a ``weather_needed`` answer (see weather.open_meteo)."""

    def __init__(self, **kwargs):
        # No max_length here: DRF would apply it to the *parsed* value (one entry per grid cell).
        # parse_supplied limits the number of chunks and cells itself.
        super().__init__(child=serializers.DictField(), required=False, **kwargs)

    def to_internal_value(self, data):
        chunks = super().to_internal_value(data)
        try:
            return parse_supplied(chunks)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None


class TripPlanSerializer(serializers.Serializer):
    origin = PlaceSerializer()
    destination = PlaceSerializer()
    departure = serializers.DateTimeField(validators=[validate_departure_time])
    load_lbs = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LBS)
    weather = SuppliedWeatherField()


MAX_HEATMAP_ROUTES = 3
MAX_ROUTE_POINTS = 6000


class HeatmapSerializer(serializers.Serializer):
    """Route geometries as returned by the trip plan: lists of [lon, lat]."""

    routes = serializers.ListField(
        child=serializers.ListField(
            child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
            min_length=2,
            max_length=MAX_ROUTE_POINTS,
        ),
        min_length=1,
        max_length=MAX_HEATMAP_ROUTES,
    )
    # The heatmap is requested right after a plan, so it tolerates a slightly older departure.
    departure = serializers.DateTimeField(
        validators=[lambda v: validate_departure_time(v, past_grace=HEATMAP_PAST_GRACE)]
    )
    load_lbs = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LBS)
    weather = SuppliedWeatherField()

    def validate_routes(self, routes):
        out = []
        for route in routes:
            for lon, lat in route:
                if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                    raise serializers.ValidationError("Coordinates must be [lon, lat] in degrees.")
            out.append([(lat, lon) for lon, lat in route])
        return out


class GeocodeSerializer(serializers.Serializer):
    q = serializers.CharField(max_length=200, trim_whitespace=True)
