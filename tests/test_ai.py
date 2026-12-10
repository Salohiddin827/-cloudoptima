import math
import numpy as np
import pytest
from backend.ml_engine import demo_history, forecast_series
from backend.ai_api import estimate_cost, build_recommendations


def test_sample_dataset_has_288_valid_rows():
    data = demo_history()
    assert len(data) == 288
    assert data[['cpu', 'memory']].notna().all().all()
    assert data['cpu'].between(0, 100).all()
    assert data['memory'].between(0, 100).all()


def test_forecast_is_bounded_and_reports_holdout_metrics():
    result = forecast_series(np.linspace(20, 60, 100))
    assert 0 <= result['predicted_percent'] <= 100
    assert result['mae'] >= 0
    assert result['test_samples'] > 0


def test_forecast_rejects_insufficient_data():
    with pytest.raises(ValueError):
        forecast_series([1, 2, 3])


def test_cost_estimate_and_custom_rates():
    result = estimate_cost(2, 0.01, 0.005)
    assert result['estimated_cost_usd']['hourly'] == 0.03
    assert result['estimated_cost_usd']['daily'] == 0.72
    assert result['estimated_cost_usd']['monthly_30_day'] == 21.6


@pytest.mark.parametrize('rate', [-1, float('nan'), float('inf')])
def test_cost_rejects_invalid_rates(rate):
    with pytest.raises(ValueError):
        estimate_cost(2, rate, 0.01)


def test_recommendation_respects_replica_bounds():
    forecast = {'mode': 'test', 'forecast': {
        'cpu': {'predicted_percent': 95}, 'memory': {'predicted_percent': 40}}}
    result = build_recommendations(forecast, current_replicas=5, min_replicas=2, max_replicas=5)
    assert result['recommendations'][0]['action'] == 'REVIEW_CAPACITY'
    assert result['recommendations'][0]['suggested_replicas'] == 5
    assert result['automatic_scaling'] is False


def test_default_cost_calculation_matches_price_table():
    result = estimate_cost(50, 0.009, 0.003)
    assert result['estimated_cost_usd']['hourly'] == 0.6
    assert result['estimated_cost_usd']['daily'] == 14.4
    assert result['estimated_cost_usd']['monthly_30_day'] == 432.0


def test_cost_rejects_replica_count_outside_supported_range():
    with pytest.raises(ValueError):
        estimate_cost(178, 0.009, 0.003)
