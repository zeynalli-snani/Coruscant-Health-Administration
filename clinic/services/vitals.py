from dataclasses import dataclass
from datetime import timedelta
from statistics import mean

from django.utils import timezone


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str
    low: float
    high: float
    plausible_low: float
    plausible_high: float
    decimals: int = 0


METRICS = (
    Metric("heart_rate", "Heart rate", "bpm", 60, 100, 20, 250),
    Metric("systolic", "Systolic pressure", "mmHg", 90, 130, 50, 260),
    Metric("diastolic", "Diastolic pressure", "mmHg", 60, 85, 30, 160),
    Metric("glucose", "Blood glucose", "mg/dL", 70, 140, 20, 600, 1),
    Metric("spo2", "Oxygen saturation", "%", 95, 100, 50, 100),
    Metric("temperature", "Temperature", "°C", 36.1, 37.5, 30, 44, 1),
)
METRICS_BY_KEY = {metric.key: metric for metric in METRICS}
WINDOW_DAYS = 7
TREND_THRESHOLD = 0.03


def deviation(metric, value):
    if value is None:
        return None
    value = float(value)
    span = metric.high - metric.low
    if value < metric.low:
        return (metric.low - value) / span
    if value > metric.high:
        return (value - metric.high) / span
    return 0.0


def status(metric, value):
    score = deviation(metric, value)
    if score is None:
        return "missing"
    if score == 0:
        return "normal"
    return "critical" if score > 0.5 else "warning"


def latest_values(readings):
    latest = {}
    for reading in readings:
        for metric in METRICS:
            if metric.key not in latest and getattr(reading, metric.key) is not None:
                latest[metric.key] = (getattr(reading, metric.key), reading.recorded_at)
        if len(latest) == len(METRICS):
            break
    cards = []
    for metric in METRICS:
        value, when = latest.get(metric.key, (None, None))
        cards.append({"metric": metric, "value": value, "recorded_at": when, "status": status(metric, value)})
    return cards


def _window_score(readings, metric):
    scores = [deviation(metric, getattr(r, metric.key)) for r in readings if getattr(r, metric.key) is not None]
    return mean(scores) if scores else None


def assess_trend(patient, now=None):
    now = now or timezone.now()
    recent_start = now - timedelta(days=WINDOW_DAYS)
    previous_start = recent_start - timedelta(days=WINDOW_DAYS)
    readings = list(patient.readings.filter(recorded_at__gte=previous_start, recorded_at__lte=now))
    recent = [r for r in readings if r.recorded_at >= recent_start]
    previous = [r for r in readings if r.recorded_at < recent_start]

    details = []
    for metric in METRICS:
        before = _window_score(previous, metric)
        after = _window_score(recent, metric)
        if before is None or after is None:
            continue
        change = after - before
        direction = "stable"
        if change < -TREND_THRESHOLD:
            direction = "improving"
        elif change > TREND_THRESHOLD:
            direction = "worsening"
        details.append({"metric": metric, "direction": direction, "change": change})

    if not details:
        overall = "unknown"
    else:
        improving = sum(1 for d in details if d["direction"] == "improving")
        worsening = sum(1 for d in details if d["direction"] == "worsening")
        overall = "improving" if improving > worsening else "worsening" if worsening > improving else "stable"
    return {"overall": overall, "details": details, "recent_count": len(recent), "previous_count": len(previous)}


def chart_series(readings):
    ordered = sorted(readings, key=lambda r: r.recorded_at)
    series = {"labels": [r.recorded_at.isoformat() for r in ordered]}
    for metric in METRICS:
        series[metric.key] = [None if getattr(r, metric.key) is None else float(getattr(r, metric.key)) for r in ordered]
    series["ranges"] = {m.key: [m.low, m.high] for m in METRICS}
    return series
