# CloudOptima

**AI-Based Cloud Resource Optimization and Cost Prediction Service**

CloudOptima is a course-project prototype that combines a web dashboard, FastAPI REST API, a scikit-learn CPU/RAM forecasting baseline, threshold-based optimization advice, sample-price cost estimation, Docker packaging, and Kubernetes deployment manifests.

> **Scope and honesty:** the included CSV is synthetic demonstration data. Live AI forecasts require a reachable Prometheus server with node-exporter metrics. Cost calculations use configurable sample rates, not a cloud provider billing API. Recommendations are advisory and never change replicas automatically. This repository is a reproducible academic prototype, not a secured production cloud control plane.

## 1. Features

- Overview dashboard for cluster, pod, deployment, and Docker inventory.
- CPU/RAM historical chart from Prometheus when configured; labelled demo chart otherwise.
- 15-minute CPU and RAM forecast using scikit-learn `LinearRegression`.
- Time-ordered 80/20 holdout evaluation with MAE for each metric.
- Forecast-based `SCALE_UP`, `SCALE_DOWN`, `MAINTAIN`, or `REVIEW_CAPACITY` advice.
- Configurable scale thresholds and replica bounds.
- Configurable sample-price table with hourly, daily, and 30-day estimates.
- FastAPI interactive API documentation at `/docs`.
- Docker Compose, Kubernetes Deployment/Service, and optional HPA manifests.
- Health checks, non-root container execution, input validation, and automated tests.

## 2. Architecture

```text
Browser dashboard
      | HTTP / JSON
      v
FastAPI backend -------------------- Docker Engine (optional live mode)
      |                              Kubernetes API (optional live mode)
      +---- Prometheus query API
      |
      +---- pandas data preparation
      |       +---- scikit-learn regression forecast
      |       +---- time-ordered MAE evaluation
      |
      +---- threshold recommendation engine (advisory only)
      +---- configurable sample-price estimator
```

## 3. Quick start: Docker Compose (recommended)

Requirements: Docker Desktop / Docker Engine with the Compose plugin.

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
```

Open:
- Dashboard: http://localhost:8007
- API health: http://localhost:8007/api/health
- API docs: http://localhost:8007/docs

Stop the service:

```bash
docker compose down
```

The default is `DEMO_MODE=true`; this is intentional so the project starts without cluster credentials. Local Python startup automatically reads the project-root `.env` file. Demo values are labelled in the dashboard/API.

## 4. Run locally with Python

Python 3.11 or 3.12 is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cp .env.example .env
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Run from the project root using `python -m uvicorn backend.main:app`; do not run `backend/main.py` directly because it uses package-relative imports.

## 5. Connect real Prometheus history to AI

The prediction service queries the previous 24 hours at 5-minute intervals. It requires Prometheus with node-exporter metrics including:
- `node_cpu_seconds_total` (CPU idle counter)
- `node_memory_MemAvailable_bytes`
- `node_memory_MemTotal_bytes`

For Docker Desktop, set in `.env`:

```dotenv
PROMETHEUS_URL=http://host.docker.internal:9090
```

For a Prometheus service inside the same Kubernetes cluster, use its in-cluster DNS name, for example:

```dotenv
PROMETHEUS_URL=http://monitoring-kube-prometheus-prometheus.monitoring.svc.cluster.local:9090
```

Restart after changing environment values:

```bash
docker compose up -d --force-recreate
```

Verify the source:

```bash
curl -s http://localhost:8007/api/ai/prediction
```

Expected `mode` values:
- `live-prometheus`: aligned Prometheus history was fetched and used.
- `demo-synthetic`: no Prometheus URL was configured; bundled synthetic data is used.
- `sample-fallback`: Prometheus was configured but unavailable/insufficient; bundled synthetic data is used and `data_source_error` explains why.

Do not describe `demo-synthetic` or `sample-fallback` forecasts as live predictions. A minimum of 30 aligned samples is required. The 15-minute horizon assumes 5-minute samples.

## 6. Live local Kubernetes / Docker integration

The live inventory and management endpoints use the `kubectl` and `docker` command-line tools available to the backend process. For a local Minikube demonstration, the most reliable arrangement is to run the FastAPI backend directly on the host (rather than inside the default Compose container), where your existing `kubectl` context and Docker CLI are already configured.

```bash
# Ensure your Minikube context is active
kubectl config current-context
kubectl get nodes

docker info

# In the project root, after installing backend requirements:
DEMO_MODE=false PROMETHEUS_URL=http://localhost:9090 \
python3 -m uvicorn backend.main:app --host 127.0.0.1 --port 8001
```

Use `http://localhost:8001`. If Prometheus is exposed on a different host/port, update `PROMETHEUS_URL`. If you use port 8000 already, choose another free port.

**Security:** live mode exposes read/write Kubernetes endpoints. Run only on a trusted machine/network. Use a dedicated least-privilege Kubernetes identity; do not mount an administrator kubeconfig into a public service. Docker socket access is effectively host-root access. Never commit kubeconfig files, tokens, certificates, `.env`, or cloud credentials.

## 7. Kubernetes deployment

The manifests deploy the dashboard/API with two replicas and a NodePort Service. Build an image accessible to your cluster, then:

```bash
minikube start
minikube image build -t cloudoptima:latest .
kubectl apply -f kubernetes/deployment.yaml
kubectl rollout status deployment/cloudoptima
kubectl get pods,svc
minikube service cloudoptima
```

Optional HPA (requires Metrics Server):

```bash
kubectl apply -f kubernetes/hpa.yaml
kubectl get hpa -w
```

Pod recovery demonstration:

```bash
kubectl get pods -l app=cloudoptima
kubectl delete pod <one-cloudoptima-pod-name>
kubectl get pods -l app=cloudoptima -w
```

The Kubernetes manifest defaults to demo mode to keep the in-cluster dashboard usable without embedding privileged host credentials. For actual cluster inventory/write operations, use a deliberately configured in-cluster Kubernetes API client/RBAC integration or run the backend on a trusted host with the required CLI context. Do not simply expose a privileged kubeconfig to the pod. HPA scaling is independent of the AI recommendation endpoint.

## 8. API reference

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Health, operating mode, Prometheus configuration status |
| GET | `/api/overview` | Cluster overview or labelled demo overview |
| GET | `/api/pods` | Pod inventory or demo records |
| GET | `/api/deployments` | Deployment inventory or demo records |
| GET | `/api/docker/containers` | Docker inventory or demo records |
| GET | `/api/metrics` | Historical CPU/RAM chart data from Prometheus, or labelled demo series |
| GET | `/api/ai/prediction` | CPU/RAM 15-minute forecast, source, MAE and sample count |
| GET | `/api/ai/recommendations?replicas=2` | Advisory recommendation using current replica count |
| GET | `/api/cost/estimate?replicas=2` | Sample-price cost estimate |
| POST | `/api/deployments/{name}/scale` | Scale a named deployment (live mode only) |
| POST | `/api/deployments` | Create a deployment (live mode only) |

Examples:

```bash
curl http://localhost:8007/api/health
curl http://localhost:8007/api/ai/prediction
curl 'http://localhost:8007/api/ai/recommendations?replicas=2'
curl 'http://localhost:8007/api/cost/estimate?replicas=2&cpu_rate=0.01&memory_rate=0.004'
```

## 9. Configuration

Copy `.env.example` to `.env` and adjust:

| Variable | Default | Description |
|---|---:|---|
| `DEMO_MODE` | `true` | Use labelled demo values rather than live CLI inventory |
| `PROMETHEUS_URL` | empty | Prometheus base URL for AI and metrics history |
| `CPU_SCALE_UP_THRESHOLD` | `70` | CPU scale-up advisory threshold (%) |
| `CPU_SCALE_DOWN_THRESHOLD` | `35` | CPU scale-down advisory threshold (%) |
| `MEMORY_SCALE_UP_THRESHOLD` | `80` | RAM scale-up advisory threshold (%) |
| `MEMORY_SCALE_DOWN_THRESHOLD` | `45` | RAM scale-down advisory threshold (%) |
| `MIN_REPLICAS` | `2` | Minimum suggested replica count |
| `MAX_REPLICAS` | `5` | Maximum suggested replica count |
| `SAMPLE_CPU_PRICE_PER_REPLICA_HOUR` | `0.009` | Illustrative USD rate per replica-hour |
| `SAMPLE_MEMORY_PRICE_PER_REPLICA_HOUR` | `0.003` | Illustrative USD rate per replica-hour |
| `CORS_ORIGINS` | local origins | Comma-separated browser origins |

## 10. Model and evaluation

The bundled CSV contains 288 synthetic CPU/RAM observations at five-minute intervals (24 hours). The baseline model forms features from the three most recent observations and their mean, then predicts 15 minutes ahead. Evaluation uses a chronological 80/20 split, avoiding random shuffling of time-series observations. MAE is reported in percentage points.

MAE from synthetic data is a demonstration of the evaluation pipeline, not evidence of accuracy on a real workload. For a meaningful evaluation, collect representative Prometheus history across normal and peak periods, evaluate on a later time window, and compare against simple baselines (such as last-value and moving-average forecasts) before making operational decisions.

## 11. Tests

```bash
python3 -m pip install -r backend/requirements-dev.txt
python3 -m pytest -q
```

The tests cover dataset integrity, forecast bounds, insufficient input, holdout metrics, API startup/routes, cost calculations/validation (including the 50-replica limit), and recommendation replica bounds.

## 12. Test and demonstration checklist

1. Start in demo mode and verify dashboard, `/api/health`, `/docs`.
2. Show synthetic data labels and explain why they are not live telemetry.
3. Configure Prometheus; verify `/api/ai/prediction` returns `live-prometheus` and a realistic sample count.
4. Show model MAE and discuss dataset limitations.
5. Change sample CPU/RAM price rates and verify cost estimates change.
6. In a safe Minikube environment, show Deployment/Service, scale replicas, and inspect pod state.
7. Delete one application pod and demonstrate Deployment recovery.
8. Run HPA only when Metrics Server is available; distinguish HPA behavior from AI advice.
9. Record load-test latency, success/error counts, and replica count before/after scaling if required by the course.

## 13. Known limitations

- The model is a transparent baseline regression, not a production forecasting system.
- Synthetic data is used unless Prometheus returns sufficient aligned history.
- Prometheus queries assume node-exporter metric names and 5-minute sampling.
- Recommendations are advisory; no AI-triggered scaling is performed.
- Cost estimates are sample-price calculations, not actual provider billing.
- The default demo mode uses illustrative cluster and Docker inventory.
- Live CLI integration depends on the host's kubectl/Docker setup and permissions.
- Authentication, role-based dashboard access, audit logging, TLS termination, and production-grade secrets management are outside this academic prototype.
