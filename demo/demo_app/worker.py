"""Isolated Demo Fulfillment Worker service."""

import os
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

CONTROL_TOKEN = os.getenv("DEMO_CONTROL_TOKEN", "sentinel-demo-internal-token")
JOBS_PROCESSED = Counter("demo_worker_jobs_total", "Total jobs processed by demo worker")

app = FastAPI(title="Demo Fulfillment Worker", version="1.2.0")
worker_state = {"healthy": True, "processed": 0}


@app.get("/health")
async def health():
    return {"status": "healthy" if worker_state["healthy"] else "degraded", "service": "demo-worker"}


@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/_internal/control/reset")
async def reset_worker(x_sentinel_control_token: str | None = Header(default=None)):
    if x_sentinel_control_token != CONTROL_TOKEN:
        raise HTTPException(status_code=403, detail="Invalid internal control token")
    worker_state["healthy"] = True
    return {"status": "worker_reset", "healthy": True}
