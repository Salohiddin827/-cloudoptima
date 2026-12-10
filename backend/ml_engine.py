"""CPU/RAM demand forecasting and evaluation for CloudOptima.

The demo dataset is deterministic and explicitly labelled synthetic. In live mode,
callers can supply recent observed samples (for example, from Prometheus).
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error


def demo_history(points: int = 288) -> pd.DataFrame:
    """Load the included, reproducible 24-hour sample metrics dataset."""
    dataset = pd.read_csv(__import__("pathlib").Path(__file__).resolve().parent.parent / "data" / "sample_resource_metrics.csv")
    dataset = dataset.tail(points).copy()
    dataset = dataset.rename(columns={"cpu_percent": "cpu", "memory_percent": "memory"})
    dataset["timestamp"] = pd.to_datetime(dataset["timestamp"])
    return dataset[["timestamp", "cpu", "memory"]]


def _features(values: Sequence[float], horizon_steps: int = 3) -> tuple[np.ndarray, np.ndarray]:
    series = np.asarray(values, dtype=float)
    rows, targets = [], []
    # Recent three samples plus a short moving average form the model inputs.
    for i in range(3, len(series) - horizon_steps + 1):
        window = series[i - 3:i]
        rows.append([window[-1], window[-2], window[-3], float(np.mean(window))])
        targets.append(series[i + horizon_steps - 1])
    return np.asarray(rows), np.asarray(targets)


def forecast_series(values: Sequence[float], horizon_minutes: int = 15, sample_minutes: int = 5) -> dict:
    """Fit a time-ordered baseline regression, evaluate holdout MAE, and forecast."""
    clean = np.asarray(values, dtype=float)
    clean = clean[np.isfinite(clean)]
    if len(clean) < 30:
        raise ValueError("At least 30 historical samples are required for forecasting.")
    steps = max(1, round(horizon_minutes / sample_minutes))
    X, y = _features(clean, steps)
    if len(X) < 20:
        raise ValueError("Not enough samples remain after preparing forecast windows.")
    split = max(10, int(len(X) * 0.8))
    model = LinearRegression().fit(X[:split], y[:split])
    holdout_predictions = model.predict(X[split:])
    mae = float(mean_absolute_error(y[split:], holdout_predictions)) if len(y[split:]) else 0.0
    recent = clean[-3:].tolist()
    feature = np.array([[recent[-1], recent[-2], recent[-3], float(np.mean(recent))]])
    prediction = float(np.clip(model.predict(feature)[0], 0, 100))
    return {
        "predicted_percent": round(prediction, 2),
        "horizon_minutes": int(horizon_minutes),
        "mae": round(mae, 2),
        "model": "scikit-learn LinearRegression",
        "training_samples": int(split),
        "test_samples": int(len(y) - split),
        "sample_interval_minutes": int(sample_minutes),
    }


def evaluate_history(values: Sequence[float], horizon_minutes: int = 15, sample_minutes: int = 5) -> dict:
    """Return a transparent time-ordered holdout evaluation summary."""
    result = forecast_series(values, horizon_minutes, sample_minutes)
    return {key: result[key] for key in ("mae", "training_samples", "test_samples", "model", "horizon_minutes")}
