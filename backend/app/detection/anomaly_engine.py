"""Deterministic anomaly detection engine with explicit math and zero-denominator guards."""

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
    pred = int(model.predict([[current_value]])[0])  # -1 = anomaly, 1 = normal
    score = float(model.decision_function([[current_value]])[0])
    return {
        "executed": True,
        "is_outlier": pred == -1,
        "raw_decision_score": round(score, 4),
        "is_probability": False,
    }


async def _next_incident_code(db: AsyncSession) -> str:
    res = await db.execute(select(Incident.incident_code).order_by(desc(Incident.created_at)).limit(50))
    codes = [c for c in res.scalars().all() if c.startswith("INC-")]
    max_num = 0
    for code in codes:
        try:
            max_num = max(max_num, int(code.split("-")[1]))
        except (IndexError, ValueError):
            continue
    return f"INC-{max_num + 1:03d}"


async def evaluate_and_detect_anomalies(
    db: AsyncSession,
    workspace_id: str,
    config: ThresholdConfig | None = None,
) -> dict[str, Any]:
    """Inspect current telemetry & service health, detect anomalies, and open/update incidents."""
    cfg = config or ThresholdConfig()
    snapshot = await fetch_live_metrics_snapshot(db, workspace_id)
    provenance, experiment_id = await current_provenance(db, workspace_id)
    metrics = snapshot.get("metrics", {})
    now = datetime.now(timezone.utc)

    res = await db.execute(select(Service).where(Service.workspace_id == workspace_id))
    services = list(res.scalars().all())
    svc_by_slug = {s.slug: s for s in services}
    demo_api = svc_by_slug.get("demo-api")

    detected_anomalies: list[dict[str, Any]] = []

    # 1. Check service down / degraded states (e.g., DB unavailable)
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
                    "message": f"Service '{svc.slug}' reported status '{svc.status}' during health probe.",
                }
            )

    # 2. Check deterministic Prometheus metric anomalies
    if demo_api and snapshot.get("available"):
        # Load recent baseline observations for demo-api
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
        if err_pct is not None and err_pct >= cfg.error_rate_pct_warning:
            sev = "critical" if err_pct >= cfg.error_rate_pct_critical else "high"
            detected_anomalies.append(
                {
                    "service": demo_api,
                    "metric_name": "error_rate_pct",
                    "observed_value": err_pct,
                    "baseline_value": 0.5,
                    "threshold_value": cfg.error_rate_pct_warning,
                    "time_window": "1m",
                    "severity": sev,
                    "detection_method": "threshold_error_rate",
                    "source": "prometheus",
                    "message": f"HTTP 5xx error rate reached {err_pct:.2f}% (threshold {cfg.error_rate_pct_warning}%).",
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
                    "message": f"Memory utilization reached {mem_pct:.1f}% (threshold {cfg.memory_pct_warning}%).",
                }
            )

    if not detected_anomalies:
        return {
            "anomalies_detected": 0,
            "alerts": [],
            "incident_id": None,
            "provenance": provenance,
        }

    # Check if an open incident already exists for this workspace & experiment/primary symptom
    open_statuses = (
        "detected",
        "investigating",
        "root_cause_identified",
        "awaiting_approval",
        "recovery_running",
        "verifying",
    )
    res = await db.execute(
        select(Incident)
        .where(Incident.workspace_id == workspace_id, Incident.status.in_(open_statuses))
        .order_by(desc(Incident.created_at))
        .limit(1)
    )
    incident = res.scalar_one_or_none()

    affected = sorted({a["service"].slug for a in detected_anomalies})
    top = detected_anomalies[0]
    if not incident:
        code = await _next_incident_code(db)
        incident = Incident(
            incident_code=code,
            workspace_id=workspace_id,
            primary_service_id=top["service"].id,
            title=f"{top['service'].name}: {top['metric_name']} anomaly detected",
            description=top["message"],
            severity=top["severity"],
            status="detected",
            affected_services=affected,
            provenance=provenance,
            experiment_id=experiment_id,
            detection_source="anomaly_engine",
            first_observed_at=now,
        )
        db.add(incident)
        await db.flush()
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type="incident_detected",
                actor="anomaly_engine",
                summary=f"Anomaly engine opened {code}: {top['message']}",
                details={"provenance": provenance, "affected_services": affected},
            )
        )
    else:
        merged = sorted(set(incident.affected_services or []) | set(affected))
        incident.affected_services = merged

    created_alerts: list[Alert] = []
    for item in detected_anomalies:
        alert = Alert(
            workspace_id=workspace_id,
            service_id=item["service"].id,
            incident_id=incident.id,
            metric_name=item["metric_name"],
            observed_value=item["observed_value"],
            baseline_value=item["baseline_value"],
            threshold_value=item["threshold_value"],
            time_window=item["time_window"],
            severity=item["severity"],
            detection_method=item["detection_method"],
            source=item["source"],
            provenance=provenance,
            status="firing",
            message=item["message"],
            detected_at=now,
        )
        db.add(alert)
        created_alerts.append(alert)

    await db.flush()
    return {
        "anomalies_detected": len(detected_anomalies),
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
