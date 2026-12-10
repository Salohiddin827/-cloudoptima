from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pathlib import Path
import os, subprocess, json, random, time
import re
from kubernetes import client, config
from kubernetes.config.config_exception import ConfigException
from kubernetes.client.exceptions import ApiException
from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
load_dotenv(BASE.parent / ".env")

from .ai_api import get_forecast_payload, get_prometheus_chart_payload, build_recommendations, estimate_cost

app = FastAPI(title="CloudOptima API", version="1.0.0", description="Docker and Kubernetes infrastructure dashboard")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(","), allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
app.mount('/assets', StaticFiles(directory=BASE.parent / 'frontend'), name='assets')
DEMO = os.getenv('DEMO_MODE', 'true').lower() == 'true'

try:
    config.load_incluster_config()
except ConfigException:
    try:
        config.load_kube_config()
    except Exception:
        pass

K8S_CORE = client.CoreV1Api()
K8S_APPS = client.AppsV1Api()


class ScaleRequest(BaseModel):
    replicas: int = Field(ge=0, le=20)

class DeployRequest(BaseModel):
    name: str = Field(pattern=r'^[a-z][a-z0-9-]{1,30}$')
    image: str = Field(min_length=3, max_length=200)
    replicas: int = Field(default=1, ge=1, le=10)


def command(args, timeout=8):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        if p.returncode != 0:
            return None, (p.stderr or p.stdout).strip()
        return p.stdout, None
    except FileNotFoundError:
        return None, f"{args[0]} is not installed or not available in this container"
    except subprocess.TimeoutExpired:
        return None, "Command timed out"


def kubectl_json(*args):
    out, err = command(["kubectl", *args, "-o", "json"])
    if err: return None, err
    try: return json.loads(out), None
    except Exception: return None, "Could not parse kubectl response"

@app.get('/')
def home(): return FileResponse(BASE.parent / 'frontend' / 'index.html')

@app.get('/api/health')
def health(): return {"status":"ok", "mode":"demo" if DEMO else "live", "prometheus_configured":bool(os.getenv("PROMETHEUS_URL", "").strip()), "timestamp":int(time.time())}

@app.get('/api/overview')
def overview():
    if DEMO:
        return {"mode":"demo", "cluster":"cloudoptima-local", "nodes":3, "pods":12, "running_pods":10, "deployments":4, "cpu":42, "memory":67, "network_in":18.4, "network_out":9.2, "uptime":"12d 08h", "events":[{"type":"success","text":"Deployment api-service successfully rolled out","time":"2 min ago"},{"type":"info","text":"frontend scaled to 3 replicas","time":"18 min ago"},{"type":"warning","text":"worker pod restarted","time":"1 hour ago"}]}
    try:
        nodes = K8S_CORE.list_node()
        pods = K8S_CORE.list_pod_for_all_namespaces()
        deps = K8S_APPS.list_deployment_for_all_namespaces()
    except ApiException as exc:
        raise HTTPException(503, f"Kubernetes API error: {exc.reason}")

    items = pods.items
    running = sum(1 for pod in items if pod.status.phase == "Running")
    cpu = memory = None
    try:
        history = get_prometheus_chart_payload()
        if history and history.get('cpu') and history.get('memory'):
            cpu, memory = round(history['cpu'][-1], 1), round(history['memory'][-1], 1)
    except Exception:
        pass  # Inventory remains available when Prometheus is temporarily unavailable.
    return {"mode":"live", "cluster":"connected", "nodes":len(nodes.items), "pods":len(items), "running_pods":running, "deployments":len(deps.items), "cpu":cpu,"memory":memory,"network_in":None,"network_out":None,"uptime":"—","events":[]}

@app.get('/api/pods')
def get_pods():
    if DEMO:
        return [{"name":"api-service-7c9f8d4b6-x2k4p","namespace":"default","status":"Running","restarts":0,"node":"worker-01","age":"2d"},{"name":"api-service-7c9f8d4b6-p8m1q","namespace":"default","status":"Running","restarts":0,"node":"worker-02","age":"2d"},{"name":"frontend-6b7d9f8c5-a3n2z","namespace":"default","status":"Running","restarts":1,"node":"worker-01","age":"5h"},{"name":"worker-5f6d8c9b7-w4r2t","namespace":"default","status":"Pending","restarts":0,"node":"—","age":"1m"}]
    try:
        data = K8S_CORE.list_pod_for_all_namespaces()
        return [
            {
                "name": pod.metadata.name,
                "namespace": pod.metadata.namespace or "default",
                "status": pod.status.phase or "Unknown",
                "restarts": sum(c.restart_count or 0 for c in (pod.status.container_statuses or [])),
                "node": pod.spec.node_name or "—",
                "age": pod.metadata.creation_timestamp.isoformat() if pod.metadata.creation_timestamp else "—"
            }
            for pod in data.items
        ]
    except ApiException as exc:
        raise HTTPException(503, f"Kubernetes API error: {exc.reason}")

@app.get('/api/deployments')
def get_deployments():
    if DEMO:
        return [{"name":"api-service","namespace":"default","ready":"2/2","replicas":2,"image":"cloudoptima-api:latest"},{"name":"frontend","namespace":"default","ready":"3/3","replicas":3,"image":"cloudoptima-ui:latest"},{"name":"redis","namespace":"default","ready":"1/1","replicas":1,"image":"redis:7-alpine"}]
    try:
        data = K8S_APPS.list_deployment_for_all_namespaces()
        result = []
        for deployment in data.items:
            spec = deployment.spec
            status = deployment.status
            containers = spec.template.spec.containers or []
            replicas = spec.replicas or 0
            ready = status.ready_replicas or 0
            result.append({
                "name": deployment.metadata.name,
                "namespace": deployment.metadata.namespace or "default",
                "ready": f"{ready}/{replicas}",
                "replicas": replicas,
                "image": containers[0].image if containers else "—"
            })
        return result
    except ApiException as exc:
        raise HTTPException(503, f"Kubernetes API error: {exc.reason}")

@app.get('/api/docker/containers')
def docker_containers():
    if DEMO:
        return []

    try:
        data = K8S_CORE.list_pod_for_all_namespaces()
        rows = []

        for pod in data.items:
            containers = pod.spec.containers or []
            statuses = pod.status.container_statuses or []

            for index, container in enumerate(containers):
                status = statuses[index] if index < len(statuses) else None
                rows.append({
                    "id": pod.metadata.uid[:8] if pod.metadata.uid else None,
                    "name": f"{pod.metadata.name}/{container.name}",
                    "image": container.image,
                    "status": pod.status.phase or "Unknown",
                    "ports": ",".join(str(port.container_port) for port in (container.ports or [])),
                    "restarts": status.restart_count if status else 0
                })

        return rows
    except ApiException as exc:
        raise HTTPException(503, f"Kubernetes API error: {exc.reason}")

@app.post('/api/deployments/{name}/scale')
def scale(name: str, req: ScaleRequest):
    if not __import__('re').fullmatch(r'[a-z0-9]([-a-z0-9]*[a-z0-9])?', name) or len(name) > 63:
        raise HTTPException(422, 'Invalid Kubernetes deployment name')
    if DEMO: return {"success":True,"message":f"Demo: {name} scaled to {req.replicas} replicas","replicas":req.replicas}
    try:
        K8S_APPS.patch_namespaced_deployment_scale(
            name=name,
            namespace="default",
            body={"spec": {"replicas": req.replicas}}
        )
        return {
            "success": True,
            "message": f"Deployment {name} scaled to {req.replicas} replicas",
            "replicas": req.replicas
        }
    except ApiException as exc:
        raise HTTPException(exc.status or 400, f"Kubernetes API error: {exc.reason}")

@app.post('/api/deployments')
def deploy(req: DeployRequest):
    if DEMO: return {"success":True,"message":f"Demo: deployment {req.name} created with image {req.image}"}
    deployment = client.V1Deployment(
        metadata=client.V1ObjectMeta(name=req.name),
        spec=client.V1DeploymentSpec(
            replicas=req.replicas,
            selector=client.V1LabelSelector(match_labels={"app": req.name}),
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(labels={"app": req.name}),
                spec=client.V1PodSpec(containers=[
                    client.V1Container(
                        name=req.name,
                        image=req.image,
                        ports=[client.V1ContainerPort(container_port=80)]
                    )
                ])
            )
        )
    )
    try:
        K8S_APPS.create_namespaced_deployment(
            namespace="default",
            body=deployment
        )
        return {
            "success": True,
            "message": f"Deployment {req.name} created",
            "replicas": req.replicas
        }
    except ApiException as exc:
        raise HTTPException(exc.status or 400, f"Kubernetes API error: {exc.reason}")

@app.get('/api/metrics')
def metrics():
    # Demo values are illustrative; live historical charts are sourced from Prometheus.
    if DEMO:
        return {"labels":["09:00","10:00","11:00","12:00","13:00","14:00","15:00"],"cpu":[28,35,31,48,42,55,42],"memory":[52,56,54,61,63,70,67],"mode":"demo"}
    try:
        payload = get_prometheus_chart_payload()
    except Exception as exc:
        raise HTTPException(503, f"Live historical metrics unavailable from Prometheus: {str(exc)[:200]}")
    if not payload:
        raise HTTPException(503, "Live historical charts require PROMETHEUS_URL and node-exporter metrics.")
    return payload


@app.get('/api/ai/prediction')
def ai_prediction():
    """Predict CPU and RAM demand 15 minutes ahead using a baseline ML model."""
    try:
        return get_forecast_payload()
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(503, str(exc))


@app.get('/api/ai/recommendations')
def ai_recommendations(replicas: int = 2):
    """Return scale-up, scale-down or maintain advice from forecast thresholds."""
    if replicas < 1 or replicas > 50:
        raise HTTPException(422, 'replicas must be between 1 and 50')
    try:
        forecast = get_forecast_payload()
        return build_recommendations(forecast, replicas, min_replicas=int(os.getenv('MIN_REPLICAS', '2')), max_replicas=int(os.getenv('MAX_REPLICAS', '5')))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(503, str(exc))


@app.get('/api/cost/estimate')
def cost_estimate(replicas: int = 2, cpu_rate: float | None = None, memory_rate: float | None = None):
    """Calculate an estimate using the configurable sample resource-price table."""
    try:
        return estimate_cost(replicas, cpu_rate, memory_rate)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
