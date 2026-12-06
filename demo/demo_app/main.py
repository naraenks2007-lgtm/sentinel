"""Isolated Demo Orders API instrumented with Prometheus, JSON Logs, OpenTelemetry, and bounded fault hooks."""

import asyncio
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

# --- Structured JSON Logging (collected by Promtail -> Loki) ---
class DemoJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": record.levelname,
                "service": "demo-api",
                "message": record.getMessage(),
            }
        )


logger = logging.getLogger("demo-api")
logger.setLevel(logging.INFO)
_handler = logging.StreamHandler()
_handler.setFormatter(DemoJsonFormatter())
logger.handlers = [_handler]

# --- Prometheus Metrics ---
REQUEST_COUNT = Counter(
    "demo_http_requests_total",
    "Total HTTP requests handled by Demo Orders API",
    ["method", "path", "status"],
)
REQUEST_LATENCY = Histogram(
    "demo_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
CPU_GAUGE = Gauge("demo_simulated_cpu_percent", "Simulated/observed CPU utilization percent")
MEM_GAUGE = Gauge("demo_simulated_memory_percent", "Simulated/observed memory utilization percent")
ACTIVE_FAULTS_GAUGE = Gauge("demo_active_faults", "Count of active simulated faults")

CPU_GAUGE.set(18.5)
MEM_GAUGE.set(34.0)
ACTIVE_FAULTS_GAUGE.set(0)

# --- Configuration ---
CONTROL_TOKEN = os.getenv("DEMO_CONTROL_TOKEN", "sentinel-demo-internal-token")
DEMO_DATABASE_URL = os.getenv("DEMO_DATABASE_URL", "")
OTEL_ENDPOINT = os.getenv("OTEL_ENDPOINT", "")
SENTINEL_OTLP_RECEIVER = os.getenv("SENTINEL_OTLP_RECEIVER", "")

engine = create_async_engine(DEMO_DATABASE_URL, pool_pre_ping=True) if DEMO_DATABASE_URL else None

# --- Bounded Fault State ---
fault_state: dict[str, Any] = {
    "api_latency_spike": False,
    "latency_ms": 0,
    "http_5xx_spike": False,
    "database_unavailable": False,
    "cpu_overload": False,
    "memory_pressure": False,
    "feature_flag_buggy": False,
    "expires_at": None,
}
_memory_ballast: list[bytes] = []


def _reset_faults() -> None:
    fault_state.update(
        {
            "api_latency_spike": False,
            "latency_ms": 0,
            "http_5xx_spike": False,
            "database_unavailable": False,
            "cpu_overload": False,
            "memory_pressure": False,
            "feature_flag_buggy": False,
            "expires_at": None,
        }
    )
    _memory_ballast.clear()
    CPU_GAUGE.set(18.5)
    MEM_GAUGE.set(34.0)
    ACTIVE_FAULTS_GAUGE.set(0)


def _check_expiry() -> None:
    exp = fault_state.get("expires_at")
    if exp and time.time() > exp:
        logger.info("Fault experiment timer expired; resetting isolated demo faults.")
        _reset_faults()


def _active_fault_flags() -> dict[str, bool]:
    _check_expiry()
    return {
        k: bool(fault_state[k])
        for k in (
            "api_latency_spike",
            "http_5xx_spike",
            "database_unavailable",
            "cpu_overload",
            "memory_pressure",
            "feature_flag_buggy",
        )
    }


def _verify_token(token: str | None) -> None:
    if token != CONTROL_TOKEN:
        raise HTTPException(status_code=403, detail="Invalid internal control token")


class FaultTriggerRequest(BaseModel):
    fault_type: str
    duration_seconds: int = Field(default=60, ge=5, le=300)
    intensity: str = "medium"


app = FastAPI(title="Demo Orders API", version="1.2.0")

# OpenTelemetry setup
resource = Resource.create({"service.name": "demo-api"})
provider = TracerProvider(resource=resource)
if OTEL_ENDPOINT:
    exporter = OTLPSpanExporter(endpoint=f"{OTEL_ENDPOINT.rstrip('/')}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter))
trace.set_tracer_provider(provider)
FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health")


async def _forward_span_summary(path: str, duration_ms: float, status_code: int) -> None:
    if not SENTINEL_OTLP_RECEIVER:
        return
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            await client.post(
                SENTINEL_OTLP_RECEIVER,
                json={
                    "spans": [
                        {
                            "trace_id": uuid.uuid4().hex,
                            "span_id": uuid.uuid4().hex[:16],
                            "service_name": "demo-api",
                            "operation": f"HTTP {path}",
                            "duration_ms": round(duration_ms, 2),
                            "status_code": status_code,
                            "status": "ERROR" if status_code >= 500 else "OK",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        }
                    ]
                },
            )
    except Exception:
        pass


@app.middleware("http")
async def metrics_and_logging_middleware(request: Request, call_next):
    start = time.perf_counter()
    path = request.url.path
    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception as exc:
        logger.error("Unhandled exception on %s: %s", path, exc)
        status_code = 500
        response = JSONResponse(status_code=500, content={"error": "internal_demo_error"})

    elapsed = time.perf_counter() - start
    if path != "/metrics":
        REQUEST_COUNT.labels(method=request.method, path=path, status=str(status_code)).inc()
        REQUEST_LATENCY.labels(method=request.method, path=path).observe(elapsed)
        asyncio.create_task(_forward_span_summary(path, elapsed * 1000.0, status_code))
    return response


@app.get("/metrics")
async def prometheus_metrics():
    _check_expiry()
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/health")
async def health():
    flags = _active_fault_flags()
    if flags["database_unavailable"]:
        logger.error("Health check failed: simulated database_unavailable fault active")
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "service": "demo-api", "db_connected": False, "active_faults": flags},
        )
    return {"status": "healthy", "service": "demo-api", "db_connected": True, "active_faults": flags}


@app.get("/health/db")
async def health_db():
    flags = _active_fault_flags()
    if flags["database_unavailable"]:
        logger.error("DB health probe failed: connection pool exhausted (simulated)")
        return JSONResponse(status_code=503, content={"status": "down", "error": "DB connection pool exhausted"})
    if engine:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:
            logger.error("Real DB connection error: %s", exc)
            return JSONResponse(status_code=503, content={"status": "down", "error": str(exc)})
    return {"status": "healthy", "database": "demo-postgres"}


@app.get("/orders")
async def list_orders():
    flags = _active_fault_flags()

    if flags["api_latency_spike"] or flags["feature_flag_buggy"]:
        delay = (fault_state.get("latency_ms") or 1200) / 1000.0
        logger.warning("Slow order query detected: latency_delay=%.2fs", delay)
        await asyncio.sleep(delay)

    if flags["cpu_overload"]:
        end_burn = time.perf_counter() + 0.15
        while time.perf_counter() < end_burn:
            _ = sum(i * i for i in range(1000))

    if flags["database_unavailable"]:
        logger.error("psycopg.OperationalError: connection pool exhausted on demo-postgres")
        raise HTTPException(status_code=503, detail="Database connection pool exhausted")

    if flags["http_5xx_spike"]:
        logger.error("RuntimeError: Simulated HTTP 500 failure in Orders checkout handler")
        raise HTTPException(status_code=500, detail="Simulated checkout processing failure")

    return {
        "service": "demo-api",
        "orders": [
            {"id": "ORD-1001", "status": "fulfilled", "amount": 49.99},
            {"id": "ORD-1002", "status": "processing", "amount": 129.00},
        ],
    }


@app.post("/_internal/fault")
async def inject_fault(
    payload: FaultTriggerRequest,
    x_sentinel_control_token: str | None = Header(default=None),
):
    _verify_token(x_sentinel_control_token)
    ft = payload.fault_type
    fault_state["expires_at"] = time.time() + payload.duration_seconds

    if ft == "api_latency_spike":
        fault_state["api_latency_spike"] = True
        fault_state["latency_ms"] = 1800 if payload.intensity == "high" else 1100
        fault_state["feature_flag_buggy"] = True
    elif ft == "http_5xx_spike":
        fault_state["http_5xx_spike"] = True
    elif ft == "database_unavailable":
        fault_state["database_unavailable"] = True
    elif ft == "cpu_overload":
        fault_state["cpu_overload"] = True
        CPU_GAUGE.set(95.2 if payload.intensity == "high" else 88.4)
    elif ft == "memory_pressure":
        fault_state["memory_pressure"] = True
        _memory_ballast.append(b"x" * (16 * 1024 * 1024))
        MEM_GAUGE.set(93.8 if payload.intensity == "high" else 87.5)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported fault type: {ft}")

    active_count = sum(1 for v in _active_fault_flags().values() if v)
    ACTIVE_FAULTS_GAUGE.set(active_count)
    logger.warning("Injected isolated fault '%s' for %ss (intensity=%s)", ft, payload.duration_seconds, payload.intensity)
    return {"status": "fault_active", "fault_type": ft, "active_faults": _active_fault_flags()}


@app.post("/_internal/control/reset")
async def control_reset(x_sentinel_control_token: str | None = Header(default=None)):
    _verify_token(x_sentinel_control_token)
    _reset_faults()
    logger.info("Demo API configuration and fault state restored to healthy defaults.")
    return {"status": "restored", "active_faults": _active_fault_flags()}


@app.post("/_internal/control/feature-flag/disable")
async def disable_feature_flag(x_sentinel_control_token: str | None = Header(default=None)):
    _verify_token(x_sentinel_control_token)
    fault_state["feature_flag_buggy"] = False
    fault_state["api_latency_spike"] = False
    fault_state["latency_ms"] = 0
    ACTIVE_FAULTS_GAUGE.set(sum(1 for v in _active_fault_flags().values() if v))
    logger.info("Disabled simulated faulty feature flag on Demo API.")
    return {"status": "feature_flag_disabled", "active_faults": _active_fault_flags()}
