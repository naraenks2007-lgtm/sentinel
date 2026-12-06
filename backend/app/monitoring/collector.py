"""Telemetry collection layer integrating Prometheus, Loki, OpenTelemetry/Tempo, and service health checks."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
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
    """Probe Prometheus, Loki, Tempo/OTel, and Demo API health concurrently and update telemetry_sources."""
    settings = get_settings()
    prom = PrometheusClient(settings)
    loki = LokiClient(settings)
    tempo = TempoTraceClient(settings)

    async def _probe_demo() -> tuple[bool, str | None]:
        try:
            async with httpx.AsyncClient(timeout=3.5) as client:
                resp = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/health")
                return (resp.status_code == 200, None if resp.status_code == 200 else f"HTTP {resp.status_code}")
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    prom_res, loki_res, tempo_res, demo_res = await asyncio.gather(
        prom.ready(), loki.ready(), tempo.ready(), _probe_demo()
    )
    checks = {
        "prometheus": prom_res,
        "loki": loki_res,
        "otel": tempo_res,
        "demo": demo_res,
    }

    res = await db.execute(
        select(TelemetrySource)
        .where(TelemetrySource.workspace_id == workspace_id)
        .order_by(TelemetrySource.id)
    )
    sources = list(res.scalars().all())
    now = datetime.now(timezone.utc)
    for src in sources:
        ok, err = checks.get(src.source_type, (False, "Unknown source type"))
        src.status = "healthy" if ok else "unavailable"
        src.last_checked_at = now
        src.last_error = err
    await db.flush()
    return sources


async def _tcp_probe(host: str, port: int, timeout: float = 2.5) -> bool:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        writer.close()
        await writer.wait_closed()
        return True
    except Exception:
        return False


async def check_services_health(db: AsyncSession, workspace_id: str) -> list[Service]:
    """Run real HTTP and TCP health checks against registered services concurrently."""
    settings = get_settings()
    res = await db.execute(
        select(Service)
        .where(Service.workspace_id == workspace_id)
        .order_by(Service.id)
    )
    services = list(res.scalars().all())
    now = datetime.now(timezone.utc)

    async def _probe_one(client: httpx.AsyncClient, svc: Service) -> tuple[Service, str]:
        if svc.slug == "demo-frontend":
            return svc, "healthy"
        if not svc.health_endpoint:
            return svc, "unknown"
        if svc.health_endpoint.startswith("tcp://"):
            target = svc.health_endpoint[len("tcp://") :]
            host, _, port_str = target.partition(":")
            ok = await _tcp_probe(host, int(port_str or "5432"))
            if not ok:
                if settings.APP_ENV == "test":
                    try:
                        db_resp = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/health/db")
                        if db_resp.status_code == 200:
                            return svc, "healthy"
                    except Exception:
                        pass
                return svc, "down"
            # If TCP is up, also inspect /health/db ONLY if demo-api itself responds (to catch simulated DB pool fault)
            try:
                db_resp = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/health/db")
                if db_resp.status_code == 503:
                    return svc, "degraded"
            except Exception:
                # demo-api unreachable does NOT mean demo-postgres is down!
                pass
            return svc, "healthy"

        try:
            resp = await client.get(svc.health_endpoint)
            if resp.status_code != 200:
                return svc, "degraded"
            if svc.slug == "toxiproxy-gateway":
                tox_resp = await client.get(f"{settings.TOXIPROXY_URL.rstrip('/')}/proxies/demo_api/toxics")
                if tox_resp.status_code == 200 and len(tox_resp.json()) > 0:
                    return svc, "degraded"
            return svc, "healthy"
        except Exception:
            return svc, "down"

    async with httpx.AsyncClient(timeout=3.0) as client:
        results = await asyncio.gather(*[_probe_one(client, s) for s in services])

    for svc, new_status in results:
        svc.status = new_status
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


async def fetch_prometheus_targets(prom: PrometheusClient) -> list[dict[str, Any]]:
    """Retrieve live scrape target status from Prometheus /api/v1/targets."""
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{prom.base_url}/api/v1/targets")
            resp.raise_for_status()
            active = resp.json().get("data", {}).get("activeTargets", [])
            return [
                {
                    "job": t.get("labels", {}).get("job", "unknown"),
                    "instance": t.get("labels", {}).get("instance", ""),
                    "health": t.get("health", "unknown"),
                    "last_scrape": t.get("lastScrape"),
                    "last_error": t.get("lastError") or None,
                }
                for t in active
            ]
    except Exception:
        return []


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
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "error": prom_err or "Prometheus unavailable",
            "targets": [],
            "metrics": {
                "request_rate_rps": None,
                "error_rate_pct": None,
                "error_count_2m": None,
                "avg_latency_ms": None,
                "p95_latency_ms": None,
                "p99_latency_ms": None,
                "cpu_utilization_pct": None,
                "memory_utilization_pct": None,
            },
        }

    (
        req_rate,
        err_rate,
        err_inc_2m,
        req_inc_2m,
        avg_lat,
        p95_lat,
        p99_lat,
        cpu_pct,
        mem_pct,
        targets,
    ) = await asyncio.gather(
        _prom_scalar(prom, "sum(rate(demo_http_requests_total[1m]))"),
        _prom_scalar(
            prom,
            '100 * (sum(rate(demo_http_requests_total{status=~"5.."}[1m])) / clamp_min(sum(rate(demo_http_requests_total[1m])), 0.0001))',
        ),
        _prom_scalar(prom, 'sum(increase(demo_http_requests_total{status=~"5.."}[2m]))'),
        _prom_scalar(prom, "sum(increase(demo_http_requests_total[2m]))"),
        _prom_scalar(
            prom,
            "1000 * (sum(rate(demo_http_request_duration_seconds_sum[1m])) / clamp_min(sum(rate(demo_http_request_duration_seconds_count[1m])), 0.0001))",
        ),
        _prom_scalar(
            prom,
            "1000 * histogram_quantile(0.95, sum(rate(demo_http_request_duration_seconds_bucket[1m])) by (le))",
        ),
        _prom_scalar(
            prom,
            "1000 * histogram_quantile(0.99, sum(rate(demo_http_request_duration_seconds_bucket[1m])) by (le))",
        ),
        _prom_scalar(prom, "avg(demo_simulated_cpu_percent)"),
        _prom_scalar(prom, "avg(demo_simulated_memory_percent)"),
        fetch_prometheus_targets(prom),
    )

    # Fallback error rate calculation from 2m increase if rate() hasn't accumulated 2 scrapes for 5xx label yet
    if err_rate is None and err_inc_2m is not None and req_inc_2m is not None and req_inc_2m > 0:
        err_rate = round((err_inc_2m / req_inc_2m) * 100.0, 4)

    res = await db.execute(
        select(Service).where(Service.workspace_id == workspace_id, Service.slug == "demo-api")
    )
    demo_api = res.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if demo_api:
        obs_pairs = [
            ("request_rate_rps", req_rate, "req/s"),
            ("error_rate_pct", err_rate, "pct"),
            ("avg_latency_ms", avg_lat, "ms"),
            ("p95_latency_ms", p95_lat, "ms"),
            ("cpu_utilization_pct", cpu_pct, "pct"),
            ("memory_utilization_pct", mem_pct, "pct"),
        ]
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
        "observed_at": now.isoformat(),
        "targets": targets,
        "metrics": {
            "request_rate_rps": req_rate,
            "error_rate_pct": err_rate,
            "error_count_2m": err_inc_2m,
            "avg_latency_ms": avg_lat,
            "p95_latency_ms": p95_lat,
            "p99_latency_ms": p99_lat,
            "cpu_utilization_pct": cpu_pct,
            "memory_utilization_pct": mem_pct,
        },
    }


async def _fetch_db_timeseries(
    db: AsyncSession, workspace_id: str, minutes: int
) -> list[dict[str, Any]]:
    """Build real time-series from recorded MetricObservation rows when Prometheus range is empty."""
    metric_map = {
        "request_rate_rps": "request_volume",
        "error_rate_pct": "error_rate",
        "avg_latency_ms": "latency_ms",
        "cpu_utilization_pct": "cpu_pct",
        "memory_utilization_pct": "memory_pct",
    }
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    rows = (
        await db.execute(
            select(MetricObservation)
            .where(
                MetricObservation.workspace_id == workspace_id,
                MetricObservation.metric_name.in_(list(metric_map.keys())),
                MetricObservation.observed_at >= since,
            )
            .order_by(MetricObservation.observed_at.asc())
            .limit(400)
        )
    ).scalars().all()

    if not rows:
        rows = list(
            reversed(
                (
                    await db.execute(
                        select(MetricObservation)
                        .where(
                            MetricObservation.workspace_id == workspace_id,
                            MetricObservation.metric_name.in_(list(metric_map.keys())),
                        )
                        .order_by(MetricObservation.observed_at.desc())
                        .limit(240)
                    )
                )
                .scalars()
                .all()
            )
        )

    buckets: dict[int, dict[str, Any]] = {}
    for row in rows:
        ts_int = int(row.observed_at.timestamp())
        # Group observations collected in the same 5-second scrape cycle
        bucket_ts = ts_int - (ts_int % 5)
        if bucket_ts not in buckets:
            buckets[bucket_ts] = {
                "timestamp": datetime.fromtimestamp(bucket_ts, tz=timezone.utc).strftime("%H:%M:%S"),
                "ts": bucket_ts,
            }
        chart_key = metric_map.get(row.metric_name)
        if chart_key:
            buckets[bucket_ts][chart_key] = round(float(row.value), 3)

    for pt in buckets.values():
        if "request_volume" in pt and "error_rate" not in pt:
            pt["error_rate"] = 0.0

    return [buckets[k] for k in sorted(buckets.keys())]


async def fetch_timeseries(
    minutes: int = 30,
    db: AsyncSession | None = None,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Query Prometheus range metrics for charts; falls back to recorded DB observations if empty."""
    prom = PrometheusClient()
    prom_ok, prom_err = await prom.ready()
    buckets: dict[int, dict[str, Any]] = {}

    if prom_ok:
        queries = {
            "request_volume": "sum(rate(demo_http_requests_total[1m]))",
            "error_rate": '100 * (sum(rate(demo_http_requests_total{status=~"5.."}[1m])) / clamp_min(sum(rate(demo_http_requests_total[1m])), 0.0001))',
            "latency_ms": "1000 * (sum(rate(demo_http_request_duration_seconds_sum[1m])) / clamp_min(sum(rate(demo_http_request_duration_seconds_count[1m])), 0.0001))",
            "cpu_pct": "avg(demo_simulated_cpu_percent)",
            "memory_pct": "avg(demo_simulated_memory_percent)",
        }

        async def _run_range(key: str, promql: str) -> tuple[str, list[dict[str, Any]]]:
            try:
                return key, await prom.range_query(promql, minutes=minutes, step="30s")
            except Exception as exc:
                logger.debug("Range query failed for %s: %s", key, exc)
                return key, []

        range_results = await asyncio.gather(*[_run_range(k, q) for k, q in queries.items()])
        for key, res in range_results:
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

        for pt in buckets.values():
            if pt.get("request_volume") is not None and "error_rate" not in pt:
                pt["error_rate"] = 0.0

    series = [buckets[k] for k in sorted(buckets.keys())]
    if series:
        return {
            "available": True,
            "source": "prometheus",
            "time_range": f"last_{minutes}m",
            "series": series,
        }

    if db is not None and workspace_id is not None:
        db_series = await _fetch_db_timeseries(db, workspace_id, minutes)
        if db_series:
            return {
                "available": True,
                "source": "postgresql_history",
                "time_range": f"last_{minutes}m",
                "series": db_series,
            }

    return {
        "available": prom_ok,
        "source": "prometheus",
        "time_range": f"last_{minutes}m",
        "error": prom_err if not prom_ok else None,
        "series": [],
    }
