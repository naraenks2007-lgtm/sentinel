"""Deterministic anomaly detection, alert ingestion, deduplication, and incident lifecycle engine."""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np
from sklearn.ensemble import IsolationForest
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.incidents import Incident, IncidentEvent
from app.models.telemetry import Alert, MetricObservation, Service
from app.monitoring.collector import current_provenance, fetch_live_metrics_snapshot

logger = logging.getLogger(__name__)

OPEN_INCIDENT_STATUSES = (
    "detected",
    "investigating",
    "root_cause_identified",
    "awaiting_approval",
    "recovery_running",
    "verifying",
    "failed_recovery",
    "escalated",
    "reopened",
)


@dataclass
class ThresholdConfig:
    error_rate_pct_warning: float = 5.0
    error_rate_pct_critical: float = 20.0
    latency_ms_warning: float = 500.0
    latency_ms_critical: float = 1500.0
    latency_deviation_pct_threshold: float = 100.0
    cpu_pct_warning: float = 80.0
    cpu_pct_critical: float = 92.0
    memory_pct_warning: float = 82.0
    memory_pct_critical: float = 94.0
    request_rate_rps_warning: float = 0.8


def compute_error_rate(failed_requests: float, total_requests: float) -> float | None:
    """Compute error rate percentage deterministically; returns None when total_requests <= 0."""
    if total_requests <= 0:
        return None
    if failed_requests < 0:
        failed_requests = 0.0
    return round((failed_requests / total_requests) * 100.0, 4)


def compute_latency_deviation_pct(current_latency: float, baseline_latency: float) -> float | None:
    """Compute percentage latency deviation relative to baseline; returns None if baseline <= 0."""
    if baseline_latency <= 0:
        return None
    return round(((current_latency - baseline_latency) / baseline_latency) * 100.0, 2)


def compute_moving_average(values: list[float], window: int = 5) -> float | None:
    """Compute trailing moving average over up to `window` values."""
    if not values:
        return None
    subset = values[-window:]
    return round(sum(subset) / len(subset), 4)


def compute_rate_of_change(values: list[float]) -> float | None:
    """Compute percentage rate of change between previous and latest value."""
    if len(values) < 2:
        return None
    prev, curr = values[-2], values[-1]
    if prev == 0:
        return None
    return round(((curr - prev) / abs(prev)) * 100.0, 2)


def run_isolation_forest_check(historical_values: list[float], current_value: float) -> dict[str, Any]:
    """Optional Isolation Forest detector when >= 20 historical points exist.

    Note: decision_function score is NOT a probability and is explicitly labeled as an
    uncalibrated outlier score.
    """
    if len(historical_values) < 20:
        return {
            "executed": False,
            "reason": f"Insufficient history ({len(historical_values)}/20 required)",
        }
    arr = np.array(historical_values, dtype=float).reshape(-1, 1)
    model = IsolationForest(contamination="auto", random_state=42)
    model.fit(arr)
    pred = int(model.predict([[current_value]])[0])
    score = float(model.decision_function([[current_value]])[0])
    return {
        "executed": True,
        "is_outlier": pred == -1,
        "raw_decision_score": round(score, 4),
        "is_probability": False,
    }


async def _next_incident_code(db: AsyncSession) -> str:
    res = await db.execute(select(Incident.incident_code).order_by(desc(Incident.created_at)).limit(100))
    codes = [c for c in res.scalars().all() if c.startswith("INC-")]
    max_num = 0
    for code in codes:
        try:
            max_num = max(max_num, int(code.split("-")[1]))
        except (IndexError, ValueError):
            continue
    return f"INC-{max_num + 1:03d}"


def _severity_rank(sev: str) -> int:
    return {"low": 1, "medium": 2, "warning": 2, "high": 3, "critical": 4}.get(sev.lower(), 2)


def _normalize_severity(raw: str) -> str:
    val = (raw or "high").lower()
    if val in ("critical", "page"):
        return "critical"
    if val in ("high", "error"):
        return "high"
    if val in ("medium", "warning", "warn"):
        return "medium"
    return "low"


async def upsert_incident_from_alerts(
    db: AsyncSession,
    *,
    workspace_id: str,
    anomalies: list[dict[str, Any]],
    provenance: str,
    experiment_id: str | None = None,
    detection_source: str = "anomaly_engine",
) -> dict[str, Any]:
    """Deduplicate alerts by fingerprint/service and create or update the workspace incident."""
    now = datetime.now(timezone.utc)
    top = sorted(anomalies, key=lambda x: _severity_rank(x["severity"]), reverse=True)[0]
    affected = sorted({a["service"].slug for a in anomalies if a.get("service")})

    # Deduplicate against an existing open incident for the same primary service or workspace
    res = await db.execute(
        select(Incident)
        .where(
            Incident.workspace_id == workspace_id,
            Incident.status.in_(OPEN_INCIDENT_STATUSES),
        )
        .order_by(desc(Incident.created_at))
        .limit(1)
    )
    incident = res.scalar_one_or_none()

    if not incident:
        code = await _next_incident_code(db)
        primary_svc = top.get("service")
        svc_label = primary_svc.name if primary_svc else "Platform Service"
        incident = Incident(
            incident_code=code,
            workspace_id=workspace_id,
            primary_service_id=primary_svc.id if primary_svc else None,
            title=f"{svc_label}: {top['metric_name']} anomaly detected",
            description=top["message"],
            severity=_normalize_severity(top["severity"]),
            status="detected",
            affected_services=affected,
            provenance=provenance,
            experiment_id=experiment_id,
            detection_source=detection_source,
            first_observed_at=now,
            verification_status="NOT_STARTED",
        )
        db.add(incident)
        await db.flush()
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type="incident_detected",
                actor=detection_source,
                summary=f"Opened {code}: {top['message']}",
                details={"provenance": provenance, "affected_services": affected},
            )
        )
        logger.info("Created incident %s (%s) from %s", code, incident.severity, detection_source)
    else:
        merged = sorted(set(incident.affected_services or []) | set(affected))
        incident.affected_services = merged
        if _severity_rank(top["severity"]) > _severity_rank(incident.severity):
            incident.severity = _normalize_severity(top["severity"])
        if provenance == "simulated" and not incident.experiment_id and experiment_id:
            incident.experiment_id = experiment_id
            incident.provenance = "simulated"

    created_alerts: list[Alert] = []
    for item in anomalies:
        svc = item.get("service")
        fp = item.get("fingerprint") or f"{workspace_id}:{svc.slug if svc else 'unknown'}:{item['metric_name']}"
        # Deduplicate firing alert with same fingerprint on this incident
        existing_alert = (
            await db.execute(
                select(Alert).where(
                    Alert.incident_id == incident.id,
                    Alert.fingerprint == fp,
                    Alert.status == "firing",
                )
            )
        ).scalar_one_or_none()
        if existing_alert:
            existing_alert.observed_value = item["observed_value"]
            existing_alert.message = item["message"]
            existing_alert.detected_at = now
            created_alerts.append(existing_alert)
        else:
            alert = Alert(
                workspace_id=workspace_id,
                service_id=svc.id if svc else None,
                incident_id=incident.id,
                metric_name=item["metric_name"],
                observed_value=item["observed_value"],
                baseline_value=item.get("baseline_value"),
                threshold_value=item["threshold_value"],
                time_window=item.get("time_window", "1m"),
                severity=_normalize_severity(item["severity"]),
                detection_method=item["detection_method"],
                source=item["source"],
                provenance=provenance,
                status="firing",
                fingerprint=fp,
                message=item["message"],
                detected_at=now,
            )
            db.add(alert)
            created_alerts.append(alert)

    await db.flush()
    return {
        "anomalies_detected": len(anomalies),
        "alerts": [
            {
                "id": a.id,
                "metric_name": a.metric_name,
                "observed_value": a.observed_value,
                "severity": a.severity,
                "provenance": a.provenance,
                "message": a.message,
            }
            for a in created_alerts
        ],
        "incident_id": incident.id,
        "incident_code": incident.incident_code,
        "provenance": provenance,
    }


async def process_alertmanager_webhook(
    db: AsyncSession,
    workspace_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Parse Alertmanager webhook payload and route firing/resolved alerts into Sentinel incidents."""
    raw_alerts = payload.get("alerts", [])
    logger.info("Alertmanager webhook received %d alert(s)", len(raw_alerts))
    res = await db.execute(select(Service).where(Service.workspace_id == workspace_id))
    svc_by_slug = {s.slug: s for s in res.scalars().all()}
    provenance, experiment_id = await current_provenance(db, workspace_id)

    firing_items: list[dict[str, Any]] = []
    resolved_fps: list[str] = []

    for entry in raw_alerts:
        status_str = entry.get("status", "firing").lower()
        labels = entry.get("labels", {})
        annotations = entry.get("annotations", {})
        alertname = labels.get("alertname", "PrometheusAlert")
        svc_slug = labels.get("service") or labels.get("job") or "demo-api"
        svc = svc_by_slug.get(svc_slug) or svc_by_slug.get("demo-api")
        fp = entry.get("fingerprint") or f"{workspace_id}:{svc_slug}:{alertname}"

        if status_str == "resolved":
            resolved_fps.append(fp)
            continue

        summary = annotations.get("summary") or annotations.get("description") or f"Alertmanager fired {alertname}"
        firing_items.append(
            {
                "service": svc,
                "metric_name": alertname,
                "observed_value": 1.0,
                "baseline_value": 0.0,
                "threshold_value": 1.0,
                "time_window": "instant",
                "severity": _normalize_severity(labels.get("severity", "high")),
                "detection_method": "prometheus_alertmanager",
                "source": "prometheus",
                "fingerprint": fp,
                "message": summary,
            }
        )

    # Mark resolved Alertmanager fingerprints in DB (note: never auto-resolves incident without verification!)
    if resolved_fps:
        alerts_res = await db.execute(
            select(Alert).where(Alert.workspace_id == workspace_id, Alert.fingerprint.in_(resolved_fps))
        )
        for alert in alerts_res.scalars().all():
            alert.status = "resolved"
        await db.flush()

    if not firing_items:
        return {"processed": len(raw_alerts), "firing": 0, "resolved": len(resolved_fps), "incident_id": None}

    result = await upsert_incident_from_alerts(
        db,
        workspace_id=workspace_id,
        anomalies=firing_items,
        provenance=provenance,
        experiment_id=experiment_id,
        detection_source="prometheus_alertmanager",
    )
    return {"processed": len(raw_alerts), "firing": len(firing_items), "resolved": len(resolved_fps), **result}


async def evaluate_and_detect_anomalies(
    db: AsyncSession,
    workspace_id: str,
    config: ThresholdConfig | None = None,
) -> dict[str, Any]:
    """Inspect current telemetry, Prometheus targets, & service health; detect anomalies and open incidents."""
    cfg = config or ThresholdConfig()
    snapshot = await fetch_live_metrics_snapshot(db, workspace_id)
    provenance, experiment_id = await current_provenance(db, workspace_id)
    metrics = snapshot.get("metrics", {})

    res = await db.execute(select(Service).where(Service.workspace_id == workspace_id))
    services = list(res.scalars().all())
    svc_by_slug = {s.slug: s for s in services}
    demo_api = svc_by_slug.get("demo-api")

    detected_anomalies: list[dict[str, Any]] = []

    # 1. Service health probe failures (and resolve stale health alerts for currently healthy services)
    healthy_fps = [f"{workspace_id}:{s.slug}:service_health_status" for s in services if s.status == "healthy"]
    if healthy_fps:
        stale_health_alerts = (
            await db.execute(
                select(Alert).where(
                    Alert.workspace_id == workspace_id,
                    Alert.fingerprint.in_(healthy_fps),
                    Alert.status == "firing",
                )
            )
        ).scalars().all()
        for stale in stale_health_alerts:
            stale.status = "resolved"

    for svc in services:
        if svc.status in ("down", "degraded"):
            detected_anomalies.append(
                {
                    "service": svc,
                    "metric_name": "service_health_status",
                    "observed_value": 0.0 if svc.status == "down" else 0.5,
                    "baseline_value": 1.0,
                    "threshold_value": 1.0,
                    "time_window": "instant",
                    "severity": "critical" if svc.status == "down" else "high",
                    "detection_method": "health_check_probe",
                    "source": "healthcheck",
                    "fingerprint": f"{workspace_id}:{svc.slug}:service_health_status",
                    "message": f"Service '{svc.slug}' reported status '{svc.status}' during health probe.",
                }
            )

    # 2. Prometheus scrape target down check
    for target in snapshot.get("targets", []):
        if target.get("health") == "down":
            job_svc = svc_by_slug.get(target.get("job", "")) or demo_api
            if job_svc:
                detected_anomalies.append(
                    {
                        "service": job_svc,
                        "metric_name": "prometheus_target_up",
                        "observed_value": 0.0,
                        "baseline_value": 1.0,
                        "threshold_value": 1.0,
                        "time_window": "instant",
                        "severity": "critical",
                        "detection_method": "prometheus_target_scrape",
                        "source": "prometheus",
                        "fingerprint": f"{workspace_id}:{job_svc.slug}:prometheus_target_up",
                        "message": f"Prometheus target '{target.get('job')}' is DOWN: {target.get('last_error') or 'scrape failed'}",
                    }
                )

    # 3. Deterministic Prometheus metric anomalies
    if demo_api and snapshot.get("available"):
        async def _recent_values(metric_name: str) -> list[float]:
            q = (
                select(MetricObservation.value)
                .where(
                    MetricObservation.service_id == demo_api.id,
                    MetricObservation.metric_name == metric_name,
                )
                .order_by(MetricObservation.observed_at.desc())
                .limit(30)
            )
            r = await db.execute(q)
            vals = list(r.scalars().all())
            vals.reverse()
            return vals

        err_pct = metrics.get("error_rate_pct")
        err_cnt = metrics.get("error_count_2m")
        if (err_pct is not None and err_pct >= cfg.error_rate_pct_warning) or (err_cnt is not None and err_cnt >= 3.0):
            obs_err = err_pct if err_pct is not None else float(err_cnt or 0.0)
            sev = "critical" if obs_err >= cfg.error_rate_pct_critical else "high"
            detected_anomalies.append(
                {
                    "service": demo_api,
                    "metric_name": "error_rate_pct",
                    "observed_value": obs_err,
                    "baseline_value": 0.5,
                    "threshold_value": cfg.error_rate_pct_warning,
                    "time_window": "1m",
                    "severity": sev,
                    "detection_method": "threshold_error_rate",
                    "source": "prometheus",
                    "fingerprint": f"{workspace_id}:demo-api:error_rate_pct",
                    "message": f"HTTP 5xx error rate reached {obs_err:.2f}% (5xx count={err_cnt}, threshold {cfg.error_rate_pct_warning}%).",
                }
            )

        avg_lat = metrics.get("avg_latency_ms")
        if avg_lat is not None:
            hist_lat = await _recent_values("avg_latency_ms")
            baseline_lat = compute_moving_average(hist_lat[:-1], window=10) if len(hist_lat) > 1 else 50.0
            dev_pct = compute_latency_deviation_pct(avg_lat, baseline_lat or 50.0)
            if avg_lat >= cfg.latency_ms_warning or (
                dev_pct is not None and dev_pct >= cfg.latency_deviation_pct_threshold and avg_lat > 200.0
            ):
                sev = "critical" if avg_lat >= cfg.latency_ms_critical else "high"
                detected_anomalies.append(
                    {
                        "service": demo_api,
                        "metric_name": "avg_latency_ms",
                        "observed_value": avg_lat,
                        "baseline_value": baseline_lat,
                        "threshold_value": cfg.latency_ms_warning,
                        "time_window": "1m",
                        "severity": sev,
                        "detection_method": "baseline_and_threshold_latency",
                        "source": "prometheus",
                        "fingerprint": f"{workspace_id}:demo-api:avg_latency_ms",
                        "message": f"Average API latency reached {avg_lat:.1f}ms (baseline {baseline_lat:.1f}ms, deviation {dev_pct}%).",
                    }
                )

        cpu_pct = metrics.get("cpu_utilization_pct")
        if cpu_pct is not None and cpu_pct >= cfg.cpu_pct_warning:
            sev = "critical" if cpu_pct >= cfg.cpu_pct_critical else "high"
            detected_anomalies.append(
                {
                    "service": demo_api,
                    "metric_name": "cpu_utilization_pct",
                    "observed_value": cpu_pct,
                    "baseline_value": 20.0,
                    "threshold_value": cfg.cpu_pct_warning,
                    "time_window": "1m",
                    "severity": sev,
                    "detection_method": "threshold_cpu",
                    "source": "prometheus",
                    "fingerprint": f"{workspace_id}:demo-api:cpu_utilization_pct",
                    "message": f"CPU utilization reached {cpu_pct:.1f}% (threshold {cfg.cpu_pct_warning}%).",
                }
            )

        mem_pct = metrics.get("memory_utilization_pct")
        if mem_pct is not None and mem_pct >= cfg.memory_pct_warning:
            sev = "critical" if mem_pct >= cfg.memory_pct_critical else "high"
            detected_anomalies.append(
                {
                    "service": demo_api,
                    "metric_name": "memory_utilization_pct",
                    "observed_value": mem_pct,
                    "baseline_value": 35.0,
                    "threshold_value": cfg.memory_pct_warning,
                    "time_window": "1m",
                    "severity": sev,
                    "detection_method": "threshold_memory",
                    "source": "prometheus",
                    "fingerprint": f"{workspace_id}:demo-api:memory_utilization_pct",
                    "message": f"Memory utilization reached {mem_pct:.1f}% (threshold {cfg.memory_pct_warning}%).",
                }
            )

        req_rate = metrics.get("request_rate_rps")
        if req_rate is not None and req_rate >= cfg.request_rate_rps_warning:
            detected_anomalies.append(
                {
                    "service": demo_api,
                    "metric_name": "request_rate_rps",
                    "observed_value": req_rate,
                    "baseline_value": 0.1,
                    "threshold_value": cfg.request_rate_rps_warning,
                    "time_window": "1m",
                    "severity": "medium",
                    "detection_method": "threshold_traffic_spike",
                    "source": "prometheus",
                    "fingerprint": f"{workspace_id}:demo-api:request_rate_rps",
                    "message": f"Inbound request rate spiked to {req_rate:.2f} req/s (threshold {cfg.request_rate_rps_warning} req/s).",
                }
            )

    if not detected_anomalies:
        return {
            "anomalies_detected": 0,
            "alerts": [],
            "incident_id": None,
            "provenance": provenance,
        }

    return await upsert_incident_from_alerts(
        db,
        workspace_id=workspace_id,
        anomalies=detected_anomalies,
        provenance=provenance,
        experiment_id=experiment_id,
        detection_source="anomaly_engine",
    )
