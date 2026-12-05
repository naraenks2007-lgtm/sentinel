"""Telemetry collection layer integrating Prometheus, Loki, OpenTelemetry/Tempo, and service health checks."""

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.integrations.telemetry_clients import (
    LokiClient,
    PrometheusClient,
    TempoTraceClient,
)
from app.models.assistant import FaultExperiment
from app.models.telemetry import MetricObservation, Service, TelemetrySource

logger = logging.getLogger(__name__)


async def current_provenance(db: AsyncSession, workspace_id: str) -> tuple[str, str | None]:
    """Return ('simulated', experiment_id) if an active fault experiment is running, else ('real', None)."""
    res = await db.execute(
        select(FaultExperiment).where(
            FaultExperiment.workspace_id == workspace_id,
            FaultExperiment.status == "running",
        )
    )
    exp = res.scalars().first()
    if exp:
        return "simulated", exp.id
    return "real", None


async def refresh_telemetry_sources_status(db: AsyncSession, workspace_id: str) -> list[TelemetrySource]:
    """Probe Prometheus, Loki, Tempo/OTel, and Demo API health and update telemetry_sources table."""
    settings = get_settings()
    prom = PrometheusClient(settings)
    loki = LokiClient(settings)
    tempo = TempoTraceClient(settings)

    checks: dict[str, tuple[bool, str | None]] = {}
    checks["prometheus"] = await prom.ready()
    checks["loki"] = await loki.ready()
    checks["otel"] = await tempo.ready()

    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/health")
            checks["demo"] = (resp.status_code == 200, None if resp.status_code == 200 else f"HTTP {resp.status_code}")
    except Exception as exc:
        checks["demo"] = (False, f"{type(exc).__name__}: {exc}")

    res = await db.execute(select(TelemetrySource).where(TelemetrySource.workspace_id == workspace_id))
    sources = list(res.scalars().all())
    now = datetime.now(timezone.utc)
    for src in sources:
        ok, err = checks.get(src.source_type, (False, "Unknown source type"))
        src.status = "healthy" if ok else "unavailable"
        src.last_checked_at = now
        src.last_error = err
    await db.flush()
    return sources


async def check_services_health(db: AsyncSession, workspace_id: str) -> list[Service]:
    """Run real HTTP health checks against registered services with health_endpoint."""
    res = await db.execute(select(Service).where(Service.workspace_id == workspace_id))
    services = list(res.scalars().all())
    now = datetime.now(timezone.utc)

    async with httpx.AsyncClient(timeout=3.5) as client:
        for svc in services:
            if not svc.health_endpoint:
                if svc.slug == "demo-frontend":
                    svc.status = "healthy"
                    svc.last_checked_at = now
                continue
            try:
                resp = await client.get(svc.health_endpoint)
                svc.status = "healthy" if resp.status_code == 200 else "degraded"
            except Exception:
                svc.status = "down"
            svc.last_checked_at = now

    await db.flush()
    return services


async def _prom_scalar(prom: PrometheusClient, query: str) -> float | None:
    try:
        data = await prom.instant_query(query)
        result = data.get("data", {}).get("result", [])
        if not result:
            return None
        val = float(result[0]["value"][1])
        if val != val:  # NaN check
            return None
        return round(val, 4)
    except Exception:
        return None


async def fetch_live_metrics_snapshot(
    db: AsyncSession, workspace_id: str
) -> dict[str, Any]:
    """Fetch real Prometheus metrics for demo-api/demo-worker; returns nulls when unavailable (never fabricated)."""
    settings = get_settings()
    prom = PrometheusClient(settings)
    provenance, experiment_id = await current_provenance(db, workspace_id)

    prom_ok, prom_err = await prom.ready()
    if not prom_ok:
        return {
            "available": False,
            "source": "prometheus",
            "provenance": provenance,
            "experiment_id": experiment_id,
            "error": prom_err or "Prometheus unavailable",
            "metrics": {
                "request_rate_rps": None,
                "error_rate_pct": None,
                "avg_latency_ms": None,
                "p95_latency_ms": None,
                "p99_latency_ms": None,
                "cpu_utilization_pct": None,
                "memory_utilization_pct": None,
            },
        }

    req_rate = await _prom_scalar(prom, 'sum(rate(demo_http_requests_total[1m]))')
    err_rate = await _prom_scalar(
        prom,
        '100 * (sum(rate(demo_http_requests_total{status=~"5.."}[1m])) / clamp_min(sum(rate(demo_http_requests_total[1m])), 0.0001))',
    )
    avg_lat = await _prom_scalar(
        prom,
        '1000 * (sum(rate(demo_http_request_duration_seconds_sum[1m])) / clamp_min(sum(rate(demo_http_request_duration_seconds_count[1m])), 0.0001))',
    )
    p95_lat = await _prom_scalar(
        prom,
        '1000 * histogram_quantile(0.95, sum(rate(demo_http_request_duration_seconds_bucket[1m])) by (le))',
    )
    p99_lat = await _prom_scalar(
        prom,
        '1000 * histogram_quantile(0.99, sum(rate(demo_http_request_duration_seconds_bucket[1m])) by (le))',
    )
    cpu_pct = await _prom_scalar(prom, 'avg(demo_simulated_cpu_percent)')
    mem_pct = await _prom_scalar(prom, 'avg(demo_simulated_memory_percent)')

    # Also persist compact observation points for baseline history if demo-api exists
    res = await db.execute(
        select(Service).where(Service.workspace_id == workspace_id, Service.slug == "demo-api")
    )
    demo_api = res.scalar_one_or_none()
    if demo_api:
        obs_pairs = [
            ("request_rate_rps", req_rate, "req/s"),
            ("error_rate_pct", err_rate, "pct"),
            ("avg_latency_ms", avg_lat, "ms"),
            ("p95_latency_ms", p95_lat, "ms"),
            ("cpu_utilization_pct", cpu_pct, "pct"),
            ("memory_utilization_pct", mem_pct, "pct"),
        ]
        now = datetime.now(timezone.utc)
        for m_name, m_val, unit in obs_pairs:
            if m_val is not None:
                db.add(
                    MetricObservation(
                        workspace_id=workspace_id,
                        service_id=demo_api.id,
                        metric_name=m_name,
                        value=m_val,
                        unit=unit,
                        source="prometheus",
                        provenance=provenance,
                        observed_at=now,
                    )
                )
        await db.flush()

    return {
        "available": True,
        "source": "prometheus",
        "provenance": provenance,
        "experiment_id": experiment_id,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "metrics": {
            "request_rate_rps": req_rate,
            "error_rate_pct": err_rate,
            "avg_latency_ms": avg_lat,
            "p95_latency_ms": p95_lat,
            "p99_latency_ms": p99_lat,
            "cpu_utilization_pct": cpu_pct,
            "memory_utilization_pct": mem_pct,
        },
    }


async def fetch_timeseries(minutes: int = 30) -> dict[str, Any]:
    """Query Prometheus range metrics for charts; returns empty series if Prometheus has no data."""
    prom = PrometheusClient()
    prom_ok, prom_err = await prom.ready()
    if not prom_ok:
        return {
            "available": False,
            "source": "prometheus",
            "time_range": f"last_{minutes}m",
            "error": prom_err,
            "series": [],
        }

    queries = {
        "request_volume": 'sum(rate(demo_http_requests_total[1m]))',
        "error_rate": '100 * (sum(rate(demo_http_requests_total{status=~"5.."}[1m])) / clamp_min(sum(rate(demo_http_requests_total[1m])), 0.0001))',
        "latency_ms": '1000 * (sum(rate(demo_http_request_duration_seconds_sum[1m])) / clamp_min(sum(rate(demo_http_request_duration_seconds_count[1m])), 0.0001))',
        "cpu_pct": 'avg(demo_simulated_cpu_percent)',
        "memory_pct": 'avg(demo_simulated_memory_percent)',
    }

    buckets: dict[int, dict[str, Any]] = {}
    for key, promql in queries.items():
        try:
            res = await prom.range_query(promql, minutes=minutes, step="30s")
            if res:
                for ts, raw_val in res[0].get("values", []):
                    ts_int = int(float(ts))
                    if ts_int not in buckets:
                        buckets[ts_int] = {
                            "timestamp": datetime.fromtimestamp(ts_int, tz=timezone.utc).strftime("%H:%M:%S"),
                            "ts": ts_int,
                        }
                    val = float(raw_val)
                    buckets[ts_int][key] = None if val != val else round(val, 3)
        except Exception as exc:
            logger.debug("Range query failed for %s: %s", key, exc)

    series = [buckets[k] for k in sorted(buckets.keys())]
    return {
        "available": True,
        "source": "prometheus",
        "time_range": f"last_{minutes}m",
        "series": series,
    }
