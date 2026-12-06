"""Isolated Fault Injection Lab targeting strictly the demo environment."""

import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import SentinelError
from app.detection.anomaly_engine import evaluate_and_detect_anomalies
from app.models.assistant import FaultExperiment
from app.models.core import AuditLog, User
from app.monitoring.collector import check_services_health

SCENARIOS = [
    {
        "scenario_key": "api_latency_spike",
        "name": "API Latency Spike",
        "target_service": "demo-api",
        "description": "Injects artificial request delay into Demo Orders API responses.",
        "tool": "demo_api_fault_hook",
        "default_duration_seconds": 60,
    },
    {
        "scenario_key": "http_5xx_spike",
        "name": "HTTP 5xx Error Spike",
        "target_service": "demo-api",
        "description": "Triggers simulated unhandled HTTP 500 errors and stack traces on Demo Orders API.",
        "tool": "demo_api_fault_hook",
        "default_duration_seconds": 60,
    },
    {
        "scenario_key": "database_unavailable",
        "name": "Database Connection Pool / Unavailable",
        "target_service": "demo-postgres",
        "description": "Simulates PostgreSQL connection exhaustion / unavailability on Demo API.",
        "tool": "demo_api_fault_hook",
        "default_duration_seconds": 60,
    },
    {
        "scenario_key": "network_degradation",
        "name": "Network Degradation (Toxiproxy)",
        "target_service": "toxiproxy-gateway",
        "description": "Injects network latency/jitter via Toxiproxy (falls back to Demo API proxy delay).",
        "tool": "toxiproxy",
        "default_duration_seconds": 60,
    },
    {
        "scenario_key": "cpu_overload",
        "name": "Bounded CPU Overload",
        "target_service": "demo-api",
        "description": "Runs bounded CPU pressure inside the isolated Demo API container.",
        "tool": "stress_bounded",
        "default_duration_seconds": 45,
    },
    {
        "scenario_key": "traffic_spike",
        "name": "Simulated Traffic Spike (k6 / Load Burst)",
        "target_service": "demo-api",
        "description": "Sends bounded concurrent HTTP requests against Demo API endpoints.",
        "tool": "k6_or_async_burst",
        "default_duration_seconds": 45,
    },
    {
        "scenario_key": "memory_pressure",
        "name": "Bounded Memory Pressure",
        "target_service": "demo-api",
        "description": "Allocates bounded memory buffer inside isolated Demo API to trigger memory threshold.",
        "tool": "stress_bounded",
        "default_duration_seconds": 45,
    },
]

_SCENARIO_MAP = {s["scenario_key"]: s for s in SCENARIOS}


async def start_fault_experiment(
    db: AsyncSession,
    *,
    workspace_id: str,
    user: User,
    scenario_key: str,
    duration_seconds: int = 60,
    intensity: str = "medium",
) -> dict[str, Any]:
    """Start an isolated fault experiment on the demo environment and trigger anomaly evaluation."""
    if scenario_key not in _SCENARIO_MAP:
        raise SentinelError(f"Unknown fault scenario '{scenario_key}'", status_code=400)

    scenario = _SCENARIO_MAP[scenario_key]
    settings = get_settings()
    demo_api = settings.DEMO_API_URL.rstrip("/")
    headers = {"X-Sentinel-Control-Token": settings.DEMO_CONTROL_TOKEN}

    experiment = FaultExperiment(
        workspace_id=workspace_id,
        scenario_key=scenario_key,
        target_service=scenario["target_service"],
        status="running",
        duration_seconds=duration_seconds,
        parameters={"intensity": intensity, "tool": scenario["tool"]},
        is_simulated=True,
        triggered_by=user.id,
        notes="Isolated demo environment only.",
    )
    db.add(experiment)
    await db.flush()

    fault_dispatch_result: dict[str, Any] = {}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if scenario_key == "network_degradation":
                try:
                    tox_url = settings.TOXIPROXY_URL.rstrip("/")
                    r = await client.post(
                        f"{tox_url}/proxies/demo_api/toxics",
                        json={
                            "name": f"sentinel_latency_{experiment.id[:8]}",
                            "type": "latency",
                            "stream": "downstream",
                            "attributes": {"latency": 1200 if intensity == "high" else 750, "jitter": 150},
                        },
                    )
                    if r.status_code in (200, 201):
                        # Route traffic through Toxiproxy proxy listener (port 8666) so latency hits demo-api metrics
                        proxy_base = settings.TOXIPROXY_URL.rstrip("/").replace(":8474", ":8666")
                        proxy_codes = []
                        for _ in range(6):
                            try:
                                pr = await client.get(f"{proxy_base}/orders", timeout=5.0)
                                proxy_codes.append(pr.status_code)
                            except Exception:
                                proxy_codes.append(0)
                        fault_dispatch_result = {"via": "toxiproxy", "toxic": r.json(), "proxy_probes": proxy_codes}
                    else:
                        raise RuntimeError("Toxiproxy proxy not registered")
                except Exception:
                    r = await client.post(
                        f"{demo_api}/_internal/fault",
                        headers=headers,
                        json={"fault_type": "api_latency_spike", "duration_seconds": duration_seconds, "intensity": intensity},
                    )
                    fault_dispatch_result = {"via": "demo_api_fallback", "status": r.status_code}
            elif scenario_key == "traffic_spike":
                # Generate bounded concurrent load burst against isolated demo-api /orders
                async def _hit() -> int:
                    try:
                        resp = await client.get(f"{demo_api}/orders")
                        return resp.status_code
                    except Exception:
                        return 0

                codes = await asyncio.gather(*[_hit() for _ in range(65)])
                fault_dispatch_result = {"via": "async_load_burst", "requests_sent": len(codes)}
            else:
                r = await client.post(
                    f"{demo_api}/_internal/fault",
                    headers=headers,
                    json={"fault_type": scenario_key, "duration_seconds": duration_seconds, "intensity": intensity},
                )
                r.raise_for_status()
                fault_dispatch_result = r.json()
                # Generate requests so Prometheus/Loki/OTel immediately observe the fault
                for _ in range(10):
                    try:
                        await client.get(f"{demo_api}/orders")
                    except Exception:
                        pass
    except Exception as exc:
        fault_dispatch_result = {"warning": f"Demo app unreachable ({type(exc).__name__}): {exc}"}

    # Immediately probe service health & run deterministic anomaly detection
    await check_services_health(db, workspace_id)
    detection = await evaluate_and_detect_anomalies(db, workspace_id)
    if detection.get("incident_id"):
        experiment.incident_id = detection["incident_id"]

    db.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_id=user.id,
            actor_type="user",
            action="fault_lab.start",
            resource_type="fault_experiment",
            resource_id=experiment.id,
            outcome="success",
            details={"scenario_key": scenario_key, "dispatch": fault_dispatch_result},
        )
    )
    await db.flush()

    return {
        "experiment": {
            "id": experiment.id,
            "scenario_key": experiment.scenario_key,
            "target_service": experiment.target_service,
            "status": experiment.status,
            "duration_seconds": experiment.duration_seconds,
            "is_simulated": experiment.is_simulated,
            "incident_id": experiment.incident_id,
            "started_at": experiment.started_at.isoformat(),
        },
        "dispatch_result": fault_dispatch_result,
        "detection": detection,
    }


async def stop_fault_experiment(
    db: AsyncSession,
    *,
    workspace_id: str,
    experiment_id: str,
    user: User,
) -> FaultExperiment:
    """Emergency stop & cleanup for a fault experiment."""
    settings = get_settings()
    res = await db.execute(
        select(FaultExperiment).where(
            FaultExperiment.id == experiment_id,
            FaultExperiment.workspace_id == workspace_id,
        )
    )
    exp = res.scalar_one_or_none()
    if not exp:
        raise SentinelError("Fault experiment not found", status_code=404, code="not_found")

    headers = {"X-Sentinel-Control-Token": settings.DEMO_CONTROL_TOKEN}
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            await client.post(f"{settings.DEMO_API_URL.rstrip('/')}/_internal/control/reset", headers=headers)
        except Exception:
            pass
        try:
            tox_url = settings.TOXIPROXY_URL.rstrip("/")
            r = await client.get(f"{tox_url}/proxies/demo_api/toxics")
            if r.status_code == 200:
                for t in r.json():
                    await client.delete(f"{tox_url}/proxies/demo_api/toxics/{t['name']}")
        except Exception:
            pass

    exp.status = "stopped"
    exp.ended_at = datetime.now(timezone.utc)
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_id=user.id,
            actor_type="user",
            action="fault_lab.stop",
            resource_type="fault_experiment",
            resource_id=exp.id,
            outcome="success",
            details={"scenario_key": exp.scenario_key},
        )
    )
    await db.flush()
    return exp


async def list_experiments(db: AsyncSession, workspace_id: str) -> list[FaultExperiment]:
    res = await db.execute(
        select(FaultExperiment)
        .where(FaultExperiment.workspace_id == workspace_id)
        .order_by(desc(FaultExperiment.started_at))
        .limit(25)
    )
    return list(res.scalars().all())
