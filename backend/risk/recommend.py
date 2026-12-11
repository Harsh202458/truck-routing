"""Route risk summaries and the recommendation.

Ranking (lexicographic, lower is better):

1. No Travel miles   (strictly worse than Severe, so it ranks first)
2. Severe miles
3. High miles
4. Average risk      (mile-weighted mean of level scores 0-4)
5. Travel time

Miles are rounded to 0.1 mi and average risk to 0.01 before comparing, so float
noise can never decide between two routes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .levels import RiskLevel


@dataclass(frozen=True)
class ScoredSegment:
    level: RiskLevel
    miles: float


@dataclass(frozen=True)
class RouteSummary:
    route_id: str
    duration_s: float
    distance_miles: float
    miles_by_level: dict[RiskLevel, float]
    avg_risk: float
    max_level: RiskLevel

    @property
    def no_travel_miles(self) -> float:
        return self.miles_by_level[RiskLevel.NO_TRAVEL]

    @property
    def severe_miles(self) -> float:
        return self.miles_by_level[RiskLevel.SEVERE]

    @property
    def high_miles(self) -> float:
        return self.miles_by_level[RiskLevel.HIGH]

    def rank_key(self) -> tuple[float, float, float, float, float]:
        return (
            round(self.no_travel_miles, 1),
            round(self.severe_miles, 1),
            round(self.high_miles, 1),
            round(self.avg_risk, 2),
            round(self.duration_s),
        )


def summarize(route_id: str, duration_s: float, segments: Sequence[ScoredSegment]) -> RouteSummary:
    miles_by_level = {level: 0.0 for level in RiskLevel}
    for seg in segments:
        miles_by_level[seg.level] += seg.miles
    total = sum(miles_by_level.values())
    avg = sum(level.value * m for level, m in miles_by_level.items()) / total if total > 0 else 0.0
    max_level = max((s.level for s in segments if s.miles > 0), default=RiskLevel.LOW)
    return RouteSummary(
        route_id=route_id,
        duration_s=duration_s,
        distance_miles=total,
        miles_by_level=miles_by_level,
        avg_risk=avg,
        max_level=max_level,
    )


@dataclass(frozen=True)
class Recommendation:
    route_id: str
    ranking: list[str]
    reason: str
    all_routes_blocked: bool
    warnings: list[str] = field(default_factory=list)


# (name, getter, unit, comparative) in ranking order.
_CRITERIA = (
    ("No Travel miles", lambda s: s.no_travel_miles, "mi", "fewer"),
    ("Severe miles", lambda s: s.severe_miles, "mi", "fewer"),
    ("High miles", lambda s: s.high_miles, "mi", "fewer"),
    ("average risk", lambda s: s.avg_risk, "", "lower"),
)


def _fmt_duration(seconds: float) -> str:
    minutes = round(abs(seconds) / 60)
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if h else f"{m} min"


def _fmt_value(value: float, unit: str) -> str:
    return f"{value:.1f} {unit}" if unit else f"{value:.2f}"


def _deciding_difference(best: RouteSummary, other: RouteSummary) -> str | None:
    """'fewer Severe miles (0.0 mi vs 34.0 mi)' for the first criterion that separates the two routes;
    None when their weather risk ties."""
    best_key, other_key = best.rank_key(), other.rank_key()
    for i, (name, getter, unit, comparative) in enumerate(_CRITERIA):
        if best_key[i] != other_key[i]:
            mine, theirs = _fmt_value(getter(best), unit), _fmt_value(getter(other), unit)
            return f"{comparative} {name} ({mine} vs {theirs})"
    return None


def _equivalent(a: RouteSummary, b: RouteSummary) -> str:
    return f"Routes {a.route_id} and {b.route_id} are equivalent; Route {a.route_id} is listed first."


def _explain(best: RouteSummary, ordered: Sequence[RouteSummary]) -> str:
    """Explain the pick in the terms a driver asks about: why not the fastest route?"""
    others = [s for s in ordered if s is not best]
    if not others:
        return f"Route {best.route_id} is the only available route."
    fastest = min(ordered, key=lambda s: round(s.duration_s))
    if fastest is not best:
        diff = _deciding_difference(best, fastest)
        if diff is None:  # same risk and same rounded time: only input order separated them
            return _equivalent(best, fastest)
        return (
            f"Route {best.route_id} has {diff} than the fastest route, Route {fastest.route_id}. "
            f"It takes {_fmt_duration(best.duration_s - fastest.duration_s)} longer, "
            "but weather risk comes first."
        )
    runner_up = others[0]
    diff = _deciding_difference(best, runner_up)
    if diff is not None:
        return (
            f"Route {best.route_id} is the fastest route and also has {diff} than Route {runner_up.route_id}."
        )
    if round(best.duration_s) == round(runner_up.duration_s):
        return _equivalent(best, runner_up)
    return (
        f"All routes carry the same weather risk, so the fastest wins: Route {best.route_id} is "
        f"{_fmt_duration(runner_up.duration_s - best.duration_s)} faster than Route {runner_up.route_id}."
    )


def recommend(summaries: Sequence[RouteSummary]) -> Recommendation:
    if not summaries:
        raise ValueError("no routes to recommend from")
    ordered = sorted(summaries, key=lambda s: s.rank_key())  # stable: ties keep input order
    best = ordered[0]
    blocked = all(round(s.no_travel_miles, 1) > 0 for s in summaries)
    warnings: list[str] = []
    if blocked:
        warnings.append(
            "Every route crosses No Travel conditions. Consider delaying departure or reducing load."
        )
    elif round(best.severe_miles, 1) > 0:
        warnings.append("The recommended route still includes Severe conditions. Drive with caution.")
    return Recommendation(
        route_id=best.route_id,
        ranking=[s.route_id for s in ordered],
        reason=_explain(best, ordered),
        all_routes_blocked=blocked,
        warnings=warnings,
    )
