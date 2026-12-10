from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)


def test_health_and_dashboard_routes():
    assert client.get('/api/health').status_code == 200
    assert client.get('/').status_code == 200
    assert client.get('/assets/app.js').status_code == 200


def test_ai_and_cost_routes():
    prediction = client.get('/api/ai/prediction')
    assert prediction.status_code == 200
    assert prediction.json()['mode'] in {'demo-synthetic', 'sample-fallback', 'live-prometheus'}
    recommendation = client.get('/api/ai/recommendations?replicas=2')
    assert recommendation.status_code == 200
    assert recommendation.json()['automatic_scaling'] is False
    cost = client.get('/api/cost/estimate?replicas=50&cpu_rate=0.009&memory_rate=0.003')
    assert cost.status_code == 200
    assert cost.json()['estimated_cost_usd']['hourly'] == 0.6


def test_cost_api_rejects_replica_count_above_limit():
    assert client.get('/api/cost/estimate?replicas=178').status_code == 422


def test_demo_metrics_route_returns_chart_series():
    metrics = client.get('/api/metrics')
    assert metrics.status_code == 200
    payload = metrics.json()
    assert payload['mode'] == 'demo'
    assert len(payload['labels']) == len(payload['cpu']) == len(payload['memory'])
