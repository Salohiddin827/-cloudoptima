"""Forecasting data, advisory recommendations and sample-price estimates."""
from __future__ import annotations
import json, math, os, time, urllib.parse, urllib.request
from typing import Any
from .ml_engine import demo_history, forecast_series

CPU_SCALE_UP = float(os.getenv("CPU_SCALE_UP_THRESHOLD", "70"))
CPU_SCALE_DOWN = float(os.getenv("CPU_SCALE_DOWN_THRESHOLD", "35"))
MEMORY_SCALE_UP = float(os.getenv("MEMORY_SCALE_UP_THRESHOLD", "80"))
MEMORY_SCALE_DOWN = float(os.getenv("MEMORY_SCALE_DOWN_THRESHOLD", "45"))


def _prometheus_history() -> tuple[list[int], list[float], list[float]] | None:
    """Fetch aligned 5-minute cluster-average CPU and memory samples (24h)."""
    base = os.getenv("PROMETHEUS_URL", "").strip().rstrip("/")
    if not base:
        return None
    end = int(time.time())
    start = end - 24 * 60 * 60
    queries = {
        "cpu": '100 * (1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m])))',
        "memory": '100 * (1 - avg(node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes))',
    }
    series_by_metric: dict[str, dict[int, float]] = {}
    for metric, query in queries.items():
        params = urllib.parse.urlencode({"query": query, "start": start, "end": end, "step": 60})
        req = urllib.request.Request(f"{base}/api/v1/query_range?{params}", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if payload.get("status") != "success":
            raise RuntimeError(f"Prometheus query failed for {metric}")
        results = payload.get("data", {}).get("result", [])
        if not results:
            raise RuntimeError(f"Prometheus returned no {metric} history")
        # Aggregate multiple returned series by timestamp, even if a custom query is used.
        points: dict[int, list[float]] = {}
        for series in results:
            for timestamp, raw_value in series.get("values", []):
                value = float(raw_value)
                if math.isfinite(value):
                    points.setdefault(int(float(timestamp)), []).append(value)
        series_by_metric[metric] = {t: sum(v) / len(v) for t, v in points.items() if v}
    common = sorted(set(series_by_metric["cpu"]) & set(series_by_metric["memory"]))
    if len(common) < 30:
        raise RuntimeError(f"Prometheus history is insufficient: {len(common)} aligned samples; at least 30 required")
    return (common,
            [max(0.0, min(100.0, series_by_metric["cpu"][t])) for t in common],
            [max(0.0, min(100.0, series_by_metric["memory"][t])) for t in common])


def get_prometheus_chart_payload() -> dict[str, Any] | None:
    """Return aligned chart series from the same Prometheus history used by AI."""
    history = _prometheus_history()
    if not history:
        return None
    timestamps, cpu, memory = history
    return {
        "labels": [time.strftime("%H:%M", time.localtime(ts)) for ts in timestamps],
        "cpu": cpu, "memory": memory, "mode": "live-prometheus",
        "timestamps": timestamps,
    }


def get_forecast_payload() -> dict[str, Any]:
    prom_url = os.getenv("PROMETHEUS_URL", "").strip()
    source_error = None
    try:
        live_values = _prometheus_history()
    except Exception as exc:
        live_values = None
        source_error = str(exc)[:240]
    if live_values:
        timestamps, cpu_values, memory_values = live_values
        mode = "live-prometheus"
        disclaimer = "Forecast trained from aligned cluster-average Prometheus history. Forecasts are advisory, not guaranteed outcomes."
    else:
        history = demo_history()
        cpu_values, memory_values = history["cpu"].tolist(), history["memory"].tolist()
        mode = "sample-fallback" if prom_url else "demo-synthetic"
        disclaimer = "Synthetic sample dataset is being used; these are not live cluster predictions."
    sample_minutes = 1 if live_values else 5
    cpu = forecast_series(cpu_values, sample_minutes=sample_minutes)
    memory = forecast_series(memory_values, sample_minutes=sample_minutes)
    return {
        "mode": mode,
        "model": "scikit-learn LinearRegression",
        "history_points": int(min(len(cpu_values), len(memory_values))),
        "sample_interval_minutes": sample_minutes,
        "last_observation_timestamp": timestamps[-1] if live_values else None,
        "forecast": {"cpu": cpu, "memory": memory},
        "data_source_error": source_error,
        "disclaimer": disclaimer,
    }


def build_recommendations(forecast: dict[str, Any], current_replicas: int = 2,
                          min_replicas: int = 2, max_replicas: int = 5) -> dict[str, Any]:
    cpu = float(forecast["forecast"]["cpu"]["predicted_percent"])
    memory = float(forecast["forecast"]["memory"]["predicted_percent"])
    if cpu >= CPU_SCALE_UP or memory >= MEMORY_SCALE_UP:
        action = "SCALE_UP" if current_replicas < max_replicas else "REVIEW_CAPACITY"
        suggested = min(current_replicas + 1, max_replicas)
        severity = "high"
        reason = f"Forecast CPU {cpu:.1f}% or RAM {memory:.1f}% meets a scale-up threshold."
    elif cpu <= CPU_SCALE_DOWN and memory <= MEMORY_SCALE_DOWN and current_replicas > min_replicas:
        action, suggested, severity = "SCALE_DOWN", max(current_replicas - 1, min_replicas), "medium"
        reason = f"Forecast CPU {cpu:.1f}% and RAM {memory:.1f}% are both below scale-down thresholds."
    else:
        action, suggested, severity = "MAINTAIN", current_replicas, "low"
        reason = "Forecast utilization is within the configured operating band; maintain replicas and continue monitoring."
    return {"recommendations": [{"action": action, "severity": severity, "reason": reason,
                                  "suggested_replicas": suggested}],
            "current_replicas": current_replicas, "replica_bounds": {"min": min_replicas, "max": max_replicas},
            "thresholds": {"cpu_scale_up": CPU_SCALE_UP, "cpu_scale_down": CPU_SCALE_DOWN,
                           "memory_scale_up": MEMORY_SCALE_UP, "memory_scale_down": MEMORY_SCALE_DOWN},
            "source": forecast["mode"], "automatic_scaling": False}


def estimate_cost(replicas: int, cpu_rate: float | None = None, memory_rate: float | None = None) -> dict[str, Any]:
    """Sample pricing only; rates are USD per replica-hour."""
    cpu_rate = float(os.getenv("SAMPLE_CPU_PRICE_PER_REPLICA_HOUR", "0.009")) if cpu_rate is None else cpu_rate
    memory_rate = float(os.getenv("SAMPLE_MEMORY_PRICE_PER_REPLICA_HOUR", "0.003")) if memory_rate is None else memory_rate
    if not 1 <= replicas <= 50:
        raise ValueError("replicas must be between 1 and 50")
    if not all(math.isfinite(float(x)) and float(x) >= 0 for x in (cpu_rate, memory_rate)):
        raise ValueError("sample price rates must be finite, non-negative numbers")
    hourly = replicas * (float(cpu_rate) + float(memory_rate))
    return {"replicas": replicas,
            "price_table": {"cpu_usd_per_replica_hour": float(cpu_rate), "memory_usd_per_replica_hour": float(memory_rate)},
            "estimated_cost_usd": {"hourly": round(hourly, 4), "daily": round(hourly * 24, 2), "monthly_30_day": round(hourly * 720, 2)},
            "is_estimate": True, "disclaimer": "Illustrative sample-price estimate only; not connected to a cloud provider billing API."}
