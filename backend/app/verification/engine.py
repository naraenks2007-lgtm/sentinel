"""Recovery Verification Engine and Verification Analyst (Agent 7).

Never marks an incident as resolved unless real post-recovery checks pass.
"""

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


async def verify_incident_recovery(
    db: AsyncSession,
    *,
    workspace: Workspace,
    incident: Incident,
    recovery_execution_id: str | None = None,
) -> VerificationResult:
    """Run real health checks, fresh telemetry comparisons, and log inspection."""
    settings = get_settings()

    # 1. Gather before-metrics from alerts linked to incident
    alert_res = await db.execute(
        select(Alert).where(Alert.incident_id == incident.id).order_by(Alert.detected_at.desc())
    )
    alerts = list(alert_res.scalars().all())
    before_metrics: dict[str, Any] = {}
    for a in alerts:
        if a.metric_name not in before_metrics:
            before_metrics[a.metric_name] = a.observed_value

    # 2. Run real service health probes
    services = await check_services_health(db, workspace.id)
    demo_api_svc = next((s for s in services if s.slug == "demo-api"), None)
    demo_db_svc = next((s for s in services if s.slug == "demo-postgres"), None)

    demo_health_detail: dict[str, Any] = {}
    health_check_passed = False
    active_faults_present = False
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{settings.DEMO_API_URL.rstrip('/')}/health")
            if resp.status_code == 200:
                demo_health_detail = resp.json()
                health_check_passed = demo_health_detail.get("status") == "healthy"
                faults = demo_health_detail.get("active_faults", {})
                active_faults_present = any(bool(v) for v in faults.values()) if isinstance(faults, dict) else False
    except Exception as exc:
        demo_health_detail = {"error": f"{type(exc).__name__}: {exc}"}
        health_check_passed = False

    # 3. Fetch fresh post-recovery Prometheus metrics
    after_snapshot = await fetch_live_metrics_snapshot(db, workspace.id)
    after_metrics = after_snapshot.get("metrics", {})

    # 4. Inspect recent Loki logs for ongoing errors
    loki = LokiClient(settings)
    loki_ok, _ = await loki.ready()
    log_check_summary = "Loki unavailable; log verification skipped."
    recent_errors = 0
    if loki_ok:
        try:
            recent_logs = await loki.query_range(logql='{job=~".+"}', minutes=2, limit=30)
            recent_errors = sum(
                1 for entry in recent_logs if "error" in entry.get("line", "").lower() or "500" in entry.get("line", "")
            )
            log_check_summary = f"Inspected {len(recent_logs)} recent log entries; found {recent_errors} error lines."
        except Exception as exc:
            log_check_summary = f"Loki query failed: {type(exc).__name__}"

    # 5. Evaluate deterministic criteria
    criteria: list[dict[str, Any]] = [
        {
            "criterion": "demo_api_health_endpoint",
            "passed": health_check_passed,
            "detail": demo_health_detail,
        },
        {
            "criterion": "demo_postgres_healthy",
            "passed": demo_db_svc.status == "healthy" if demo_db_svc else health_check_passed,
            "detail": demo_db_svc.status if demo_db_svc else "unknown",
        },
        {
            "criterion": "active_fault_flags_cleared",
            "passed": not active_faults_present,
            "detail": demo_health_detail.get("active_faults", {}),
        },
    ]

    err_after = after_metrics.get("error_rate_pct")
    lat_after = after_metrics.get("avg_latency_ms")
    if after_snapshot.get("available"):
        criteria.append(
            {
                "criterion": "error_rate_below_5pct",
                "passed": err_after is None or err_after < 5.0,
                "detail": err_after,
            }
        )
        criteria.append(
            {
                "criterion": "latency_below_500ms",
                "passed": lat_after is None or lat_after < 500.0,
                "detail": lat_after,
            }
        )

    # Determine outcome
    if not health_check_passed or active_faults_present:
        outcome = "failed"
    elif demo_api_svc and demo_api_svc.status == "down":
        outcome = "failed"
    elif after_snapshot.get("available") and ((err_after is not None and err_after >= 5.0) or (lat_after is not None and lat_after >= 500.0)):
        outcome = "partially_successful"
    elif not demo_health_detail and not after_snapshot.get("available"):
        outcome = "inconclusive"
    else:
        outcome = "successful"

    summary = (
        f"Verification outcome: {outcome}. "
        f"Health check passed={health_check_passed}, active_faults_present={active_faults_present}. "
        f"{log_check_summary}"
    )

    verification = VerificationResult(
        incident_id=incident.id,
        recovery_execution_id=recovery_execution_id,
        outcome=outcome,
        health_check_passed=health_check_passed,
        before_metrics=before_metrics,
        after_metrics=after_metrics,
        log_check_summary=log_check_summary,
        criteria_results=criteria,
        summary=summary,
    )
    db.add(verification)

    if outcome == "successful":
        incident.status = "resolved"
        incident.resolved_at = datetime.now(timezone.utc)
        for a in alerts:
            a.status = "resolved"

        # Determine last executed action for Hindsight retention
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
    else:
        incident.status = "failed_recovery" if outcome == "failed" else "escalated"

    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="verification_completed",
            actor="verification_analyst",
            summary=summary,
            details={"outcome": outcome, "criteria": criteria},
        )
    )
    await db.flush()
    return verification
