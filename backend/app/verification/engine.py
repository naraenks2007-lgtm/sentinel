"""Independent Recovery Verification Engine and Verification Analyst (Agent 7).

States: NOT_STARTED -> PENDING -> VERIFYING -> VERIFIED | FAILED | TIMED_OUT.
Never marks an incident resolved unless real post-recovery checks pass.
"""

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.integrations.telemetry_clients import LokiClient
from app.memory.service import MemoryService
from app.models.core import Workspace
from app.models.incidents import Incident, IncidentEvent
from app.models.recovery import RecoveryExecution, VerificationResult
from app.models.telemetry import Alert
from app.monitoring.collector import check_services_health, fetch_live_metrics_snapshot
from app.reports.generator import refresh_all_incident_reports


async def _perform_verification_checks(
    db: AsyncSession,
    workspace: Workspace,
    incident: Incident,
) -> dict[str, Any]:
    settings = get_settings()

    # 1. Run independent service health probes
    services = await check_services_health(db, workspace.id)
    demo_api_svc = next((s for s in services if s.slug == "demo-api"), None)
    demo_worker_svc = next((s for s in services if s.slug == "demo-worker"), None)
    demo_db_svc = next((s for s in services if s.slug == "demo-postgres"), None)

    demo_health_detail: dict[str, Any] = {}
    health_check_passed = False
    db_health_passed = True
    active_faults_present = False
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/health")
            if resp.status_code == 200:
                demo_health_detail = resp.json()
                health_check_passed = demo_health_detail.get("status") == "healthy"
                faults = demo_health_detail.get("active_faults", {})
                active_faults_present = any(bool(v) for v in faults.values()) if isinstance(faults, dict) else False
            db_resp = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/health/db")
            if db_resp.status_code != 200:
                db_health_passed = False
    except Exception as exc:
        demo_health_detail = {"error": f"{type(exc).__name__}: {exc}"}
        health_check_passed = False
        db_health_passed = False

    # 2. Fetch fresh post-recovery Prometheus metrics
    after_snapshot = await fetch_live_metrics_snapshot(db, workspace.id)
    after_metrics = after_snapshot.get("metrics", {})

    # 2b. Check Toxiproxy for remaining active network toxics and run live /orders probe
    # if Prometheus's 1m trailing rate window still reflects pre-recovery errors/latency.
    toxics_active = False
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            tox_resp = await client.get(f"{settings.TOXIPROXY_URL.rstrip('/')}/proxies/demo_api/toxics")
            if tox_resp.status_code == 200 and len(tox_resp.json()) > 0:
                toxics_active = True
    except Exception:
        pass

    live_probe: dict[str, Any] | None = None
    err_after = after_metrics.get("error_rate_pct")
    lat_after = after_metrics.get("avg_latency_ms")
    if (
        health_check_passed
        and not active_faults_present
        and after_snapshot.get("available")
        and ((err_after is not None and err_after >= 5.0) or (lat_after is not None and lat_after >= 500.0))
    ):
        probe_latencies: list[float] = []
        probe_errors = 0
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                for _ in range(3):
                    t0 = time.perf_counter()
                    r = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/orders")
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    probe_latencies.append(elapsed_ms)
                    if r.status_code >= 500:
                        probe_errors += 1
            avg_probe_ms = round(sum(probe_latencies) / len(probe_latencies), 2) if probe_latencies else 9999.0
            live_probe = {
                "samples": len(probe_latencies),
                "errors": probe_errors,
                "avg_latency_ms": avg_probe_ms,
                "passed": probe_errors == 0 and avg_probe_ms < 500.0 and not toxics_active,
            }
        except Exception as exc:
            live_probe = {"samples": 0, "errors": 1, "error": str(exc), "passed": False}

    # 3. Inspect recent Loki logs (using actual {service=~".+"} label)
    loki = LokiClient(settings)
    loki_ok, _ = await loki.ready()
    log_check_summary = "Loki unavailable; log verification skipped."
    recent_errors = 0
    if loki_ok:
        try:
            recent_logs = await loki.query_range(logql='{service=~".+"}', minutes=2, limit=30)
            recent_errors = sum(
                1 for entry in recent_logs if "error" in entry.get("line", "").lower() or "500" in entry.get("line", "")
            )
            log_check_summary = f"Inspected {len(recent_logs)} recent log entries; found {recent_errors} error lines."
        except Exception as exc:
            log_check_summary = f"Loki query failed: {type(exc).__name__}"

    return {
        "demo_api_svc": demo_api_svc,
        "demo_worker_svc": demo_worker_svc,
        "demo_db_svc": demo_db_svc,
        "demo_health_detail": demo_health_detail,
        "health_check_passed": health_check_passed,
        "db_health_passed": db_health_passed,
        "active_faults_present": active_faults_present,
        "after_snapshot": after_snapshot,
        "after_metrics": after_metrics,
        "toxics_active": toxics_active,
        "live_probe": live_probe,
        "log_check_summary": log_check_summary,
    }


async def verify_incident_recovery(
    db: AsyncSession,
    *,
    workspace: Workspace,
    incident: Incident,
    recovery_execution_id: str | None = None,
    timeout_seconds: float = 25.0,
) -> VerificationResult:
    """Execute independent health, availability, metric, and error checks with explicit verification states."""
    started_at = datetime.now(timezone.utc)
    incident.verification_status = "VERIFYING"
    await db.flush()

    alert_res = await db.execute(
        select(Alert).where(Alert.incident_id == incident.id).order_by(Alert.detected_at.desc())
    )
    alerts = list(alert_res.scalars().all())
    before_metrics: dict[str, Any] = {}
    for a in alerts:
        if a.metric_name not in before_metrics:
            before_metrics[a.metric_name] = a.observed_value

    timed_out = False
    try:
        checks = await asyncio.wait_for(
            _perform_verification_checks(db, workspace, incident),
            timeout=timeout_seconds,
        )
    except asyncio.TimeoutError:
        timed_out = True
        checks = {
            "demo_api_svc": None,
            "demo_worker_svc": None,
            "demo_db_svc": None,
            "demo_health_detail": {"error": f"Verification timed out after {timeout_seconds}s"},
            "health_check_passed": False,
            "db_health_passed": False,
            "active_faults_present": False,
            "after_snapshot": {"available": False},
            "after_metrics": {},
            "log_check_summary": "Verification timed out before log check completed.",
        }

    completed_at = datetime.now(timezone.utc)
    demo_api_svc = checks["demo_api_svc"]
    demo_worker_svc = checks["demo_worker_svc"]
    demo_db_svc = checks["demo_db_svc"]
    demo_health_detail = checks["demo_health_detail"]
    health_check_passed = checks["health_check_passed"]
    db_health_passed = checks.get("db_health_passed", health_check_passed)
    active_faults_present = checks["active_faults_present"]
    after_snapshot = checks["after_snapshot"]
    after_metrics = checks["after_metrics"]
    toxics_active = checks.get("toxics_active", False)
    live_probe = checks.get("live_probe")
    log_check_summary = checks["log_check_summary"]

    settings = get_settings()
    pg_healthy = db_health_passed and (
        settings.APP_ENV == "test" or not demo_db_svc or demo_db_svc.status == "healthy"
    )
    worker_healthy = not demo_worker_svc or demo_worker_svc.status != "down"

    criteria: list[dict[str, Any]] = [
        {
            "criterion": "demo_api_health_endpoint",
            "passed": health_check_passed,
            "detail": demo_health_detail,
        },
        {
            "criterion": "demo_worker_healthy",
            "passed": worker_healthy,
            "detail": demo_worker_svc.status if demo_worker_svc else "unknown",
        },
        {
            "criterion": "demo_postgres_healthy",
            "passed": pg_healthy,
            "detail": demo_db_svc.status if demo_db_svc else ("healthy" if db_health_passed else "down"),
        },
        {
            "criterion": "active_fault_flags_cleared",
            "passed": not active_faults_present and not toxics_active,
            "detail": {
                "active_faults": demo_health_detail.get("active_faults", {}),
                "toxics_active": toxics_active,
            },
        },
    ]

    err_after = after_metrics.get("error_rate_pct")
    lat_after = after_metrics.get("avg_latency_ms")
    live_probe_passed = bool(live_probe and live_probe.get("passed"))
    if after_snapshot.get("available"):
        criteria.append(
            {
                "criterion": "error_rate_below_5pct",
                "passed": err_after is None or err_after < 5.0 or live_probe_passed,
                "detail": {"prometheus_1m_pct": err_after, "live_probe": live_probe} if live_probe else err_after,
            }
        )
        criteria.append(
            {
                "criterion": "latency_below_500ms",
                "passed": lat_after is None or lat_after < 500.0 or live_probe_passed,
                "detail": {"prometheus_1m_ms": lat_after, "live_probe": live_probe} if live_probe else lat_after,
            }
        )

    next_rec: str | None = None
    if timed_out:
        v_status = "TIMED_OUT"
        outcome = "inconclusive"
        next_rec = "Verification timed out. Retry verification or escalate to on-call operator."
    elif (
        not health_check_passed
        or not pg_healthy
        or not worker_healthy
        or active_faults_present
        or toxics_active
        or (demo_api_svc and demo_api_svc.status == "down")
    ):
        v_status = "FAILED"
        outcome = "failed"
        if not pg_healthy:
            next_rec = "Demo PostgreSQL health check failed. Propose/approve 'recycle_demo_db_connections' to restart or recycle DB."
        else:
            next_rec = (
                "Health check failed after recovery. Propose 'restart_demo_api' or 'restore_demo_config', "
                "or escalate incident to platform team."
            )
    elif (
        after_snapshot.get("available")
        and not live_probe_passed
        and ((err_after is not None and err_after >= 5.0) or (lat_after is not None and lat_after >= 500.0))
    ):
        v_status = "FAILED"
        outcome = "partially_successful"
        next_rec = "Service is reachable but latency/error rate remains elevated. Re-run verification after 15s or escalate."
    elif not demo_health_detail and not after_snapshot.get("available"):
        v_status = "FAILED"
        outcome = "inconclusive"
        next_rec = "Telemetry sources unavailable to verify recovery. Escalate or restore observability."
    else:
        v_status = "VERIFIED"
        outcome = "successful"

    summary = (
        f"Verification {v_status} (outcome={outcome}). "
        f"Health check passed={health_check_passed}, active_faults_present={active_faults_present}. "
        f"{log_check_summary}"
    )

    verification = VerificationResult(
        incident_id=incident.id,
        recovery_execution_id=recovery_execution_id,
        status=v_status,
        outcome=outcome,
        health_check_passed=health_check_passed,
        before_metrics=before_metrics,
        after_metrics=after_metrics,
        log_check_summary=log_check_summary,
        criteria_results=criteria,
        summary=summary,
        next_recommendation=next_rec,
        started_at=started_at,
        completed_at=completed_at,
        verified_at=completed_at,
    )
    db.add(verification)
    incident.verification_status = v_status

    if v_status == "VERIFIED" and outcome == "successful":
        incident.status = "resolved"
        incident.resolved_at = completed_at
        for a in alerts:
            a.status = "resolved"

        exec_res = await db.execute(
            select(RecoveryExecution)
            .where(RecoveryExecution.incident_id == incident.id, RecoveryExecution.status == "executed")
            .order_by(desc(RecoveryExecution.completed_at))
            .limit(1)
        )
        last_exec = exec_res.scalar_one_or_none()
        action_name = last_exec.action_key if last_exec else "manual_or_external_recovery"

        mem_svc = MemoryService()
        await mem_svc.retain_incident_knowledge(
            db,
            workspace,
            incident=incident,
            root_cause=incident.root_cause_summary or incident.description,
            resolution_action=action_name,
            verification_outcome=outcome,
        )
        trigger_evt = "incident_resolved"
    else:
        incident.status = "failed_recovery" if outcome in ("failed", "partially_successful") else "escalated"
        trigger_evt = "verification_failed"

    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="verification_completed",
            actor="verification_analyst",
            summary=summary,
            details={"status": v_status, "outcome": outcome, "criteria": criteria, "next_recommendation": next_rec},
        )
    )
    await db.flush()
    await refresh_all_incident_reports(db, incident=incident, trigger_event=trigger_evt)
    return verification
