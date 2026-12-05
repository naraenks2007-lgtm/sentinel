"""Deterministic Safety Policy Engine and Restricted Recovery Executor."""

import asyncio
import logging
import subprocess
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import PolicyViolationError, SentinelError
from app.models.core import AuditLog, User
from app.models.incidents import Incident, IncidentEvent
from app.models.recovery import ApprovalRecord, RecoveryExecution, RemediationAction

logger = logging.getLogger(__name__)

ALLOWED_DEMO_TARGETS = {"demo-api", "demo-worker", "demo-postgres", "toxiproxy-gateway"}


async def list_remediation_actions(db: AsyncSession) -> list[RemediationAction]:
    res = await db.execute(select(RemediationAction).order_by(RemediationAction.action_key))
    return list(res.scalars().all())


async def propose_recovery_action(
    db: AsyncSession,
    *,
    workspace_id: str,
    incident_id: str,
    action_key: str,
    target_service: str,
    proposed_by: str,
    rationale: str,
    expected_impact: str,
) -> RecoveryExecution:
    """Validate proposal against allowlisted action catalog and target allowlist."""
    if target_service not in ALLOWED_DEMO_TARGETS:
        raise PolicyViolationError(
            f"Target '{target_service}' is outside the isolated demo allowlist ({sorted(ALLOWED_DEMO_TARGETS)})."
        )

    act_res = await db.execute(
        select(RemediationAction).where(
            RemediationAction.action_key == action_key,
            RemediationAction.is_enabled.is_(True),
        )
    )
    action = act_res.scalar_one_or_none()
    if not action:
        raise PolicyViolationError(
            f"Action '{action_key}' is not in the backend allowlisted remediation catalog."
        )
    if target_service != action.allowed_target:
        raise PolicyViolationError(
            f"Action '{action_key}' only permits target '{action.allowed_target}', got '{target_service}'."
        )

    inc_res = await db.execute(
        select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace_id)
    )
    incident = inc_res.scalar_one_or_none()
    if not incident:
        raise SentinelError("Incident not found in workspace", status_code=404, code="not_found")

    execution = RecoveryExecution(
        workspace_id=workspace_id,
        incident_id=incident.id,
        action_id=action.id,
        action_key=action.action_key,
        target_service=target_service,
        proposed_by=proposed_by,
        rationale=rationale or action.description,
        expected_impact=expected_impact or action.description,
        risk_level=action.risk_level,
        status="pending_approval" if action.requires_approval else "approved",
    )
    db.add(execution)
    if action.requires_approval and incident.status not in ("recovery_running", "verifying", "resolved"):
        incident.status = "awaiting_approval"

    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="recovery_proposed",
            actor=proposed_by,
            summary=f"Proposed recovery action '{action.action_key}' on '{target_service}' (risk: {action.risk_level}).",
            details={"action_key": action.action_key, "target_service": target_service},
        )
    )
    await db.flush()
    return execution


async def decide_recovery_approval(
    db: AsyncSession,
    *,
    execution_id: str,
    workspace_id: str,
    approver: User,
    decision: str,
    comment: str = "",
) -> RecoveryExecution:
    """Record human operator/admin approval or rejection. AI agents can never call this."""
    if approver.role not in ("operator", "admin"):
        raise PolicyViolationError("Only operator or admin users may approve or reject recovery actions.")

    res = await db.execute(
        select(RecoveryExecution).where(
            RecoveryExecution.id == execution_id,
            RecoveryExecution.workspace_id == workspace_id,
        )
    )
    execution = res.scalar_one_or_none()
    if not execution:
        raise SentinelError("Recovery execution not found", status_code=404, code="not_found")

    if execution.status != "pending_approval":
        raise SentinelError(
            f"Cannot {decision} recovery in status '{execution.status}'.",
            status_code=409,
            code="invalid_state",
        )

    execution.status = "approved" if decision == "approved" else "rejected"
    db.add(
        ApprovalRecord(
            recovery_execution_id=execution.id,
            incident_id=execution.incident_id,
            approver_user_id=approver.id,
            decision=decision,
            comment=comment,
        )
    )
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_id=approver.id,
            actor_type="user",
            action=f"recovery.{decision}",
            resource_type="recovery_execution",
            resource_id=execution.id,
            outcome="success",
            details={"action_key": execution.action_key, "comment": comment},
        )
    )
    db.add(
        IncidentEvent(
            incident_id=execution.incident_id,
            event_type=f"recovery_{decision}",
            actor=approver.email,
            summary=f"Recovery '{execution.action_key}' {decision} by {approver.email}.",
            details={"comment": comment},
        )
    )
    await db.flush()
    return execution


async def _run_preconditions(action: RemediationAction, target_service: str) -> dict[str, Any]:
    if target_service not in ALLOWED_DEMO_TARGETS or target_service != action.allowed_target:
        return {"passed": False, "reason": "Target failed allowlist validation"}
    return {"passed": True, "checked": action.preconditions}


async def execute_approved_recovery(
    db: AsyncSession,
    *,
    execution_id: str,
    workspace_id: str,
    executor_user: User,
) -> RecoveryExecution:
    """Execute a pre-approved, policy-validated recovery action with timeout & audit logging."""
    settings = get_settings()

    res = await db.execute(
        select(RecoveryExecution).where(
            RecoveryExecution.id == execution_id,
            RecoveryExecution.workspace_id == workspace_id,
        )
    )
    execution = res.scalar_one_or_none()
    if not execution:
        raise SentinelError("Recovery execution not found", status_code=404, code="not_found")

    act_res = await db.execute(
        select(RemediationAction).where(RemediationAction.id == execution.action_id)
    )
    action = act_res.scalar_one_or_none()
    if not action or not action.is_enabled:
        raise PolicyViolationError("Remediation action is disabled or missing from registry.")

    if action.requires_approval and execution.status != "approved":
        raise PolicyViolationError(
            f"Recovery execution '{execution.id}' is '{execution.status}' and requires prior human approval."
        )

    # Verify an ApprovalRecord exists when approval is required
    if action.requires_approval:
        app_res = await db.execute(
            select(ApprovalRecord).where(
                ApprovalRecord.recovery_execution_id == execution.id,
                ApprovalRecord.decision == "approved",
            )
        )
        if not app_res.scalar_one_or_none():
            raise PolicyViolationError("Missing verified human ApprovalRecord.")

    precheck = await _run_preconditions(action, execution.target_service)
    execution.precondition_result = precheck
    if not precheck["passed"]:
        raise PolicyViolationError(precheck.get("reason", "Precondition failed"))

    inc_res = await db.execute(select(Incident).where(Incident.id == execution.incident_id))
    incident = inc_res.scalar_one()

    execution.status = "running"
    execution.started_at = datetime.now(timezone.utc)
    incident.status = "recovery_running"
    await db.flush()

    headers = {"X-Sentinel-Control-Token": settings.DEMO_CONTROL_TOKEN}
    demo_api = settings.DEMO_API_URL.rstrip("/")
    demo_worker = settings.DEMO_WORKER_URL.rstrip("/")
    output: dict[str, Any] = {}

    try:
        async with httpx.AsyncClient(timeout=float(action.timeout_seconds)) as client:
            if action.action_key == "run_demo_health_check":
                r = await client.get(f"{demo_api}/health")
                output = {"status_code": r.status_code, "body": r.json() if r.content else {}}
            elif action.action_key == "disable_faulty_feature_flag":
                r = await client.post(
                    f"{demo_api}/_internal/control/feature-flag/disable", headers=headers
                )
                r.raise_for_status()
                output = r.json()
            elif action.action_key in ("restore_demo_config", "revert_seeded_config_change"):
                r = await client.post(f"{demo_api}/_internal/control/reset", headers=headers)
                r.raise_for_status()
                output = r.json()
                # Also clear any toxiproxy toxics if Toxiproxy is up
                try:
                    tox_resp = await client.get(f"{settings.TOXIPROXY_URL.rstrip('/')}/proxies/demo_api/toxics")
                    if tox_resp.status_code == 200:
                        for toxic in tox_resp.json():
                            await client.delete(
                                f"{settings.TOXIPROXY_URL.rstrip('/')}/proxies/demo_api/toxics/{toxic['name']}"
                            )
                        output["toxiproxy_cleared"] = True
                except Exception:
                    output["toxiproxy_cleared"] = False
            elif action.action_key == "restart_demo_worker":
                if settings.ENABLE_DOCKER_RECOVERY and "sentinel-demo-worker" in settings.allowed_docker_containers:
                    proc = await asyncio.to_thread(
                        subprocess.run,
                        ["docker", "restart", "sentinel-demo-worker"],
                        capture_output=True,
                        text=True,
                        timeout=action.timeout_seconds,
                        shell=False,
                    )
                    output = {"method": "docker_restart", "returncode": proc.returncode, "stdout": proc.stdout.strip()}
                else:
                    r = await client.post(f"{demo_worker}/_internal/control/reset", headers=headers)
                    r.raise_for_status()
                    output = {"method": "control_plane_reset", "response": r.json()}
            elif action.action_key == "restart_demo_api":
                if settings.ENABLE_DOCKER_RECOVERY and "sentinel-demo-api" in settings.allowed_docker_containers:
                    proc = await asyncio.to_thread(
                        subprocess.run,
                        ["docker", "restart", "sentinel-demo-api"],
                        capture_output=True,
                        text=True,
                        timeout=action.timeout_seconds,
                        shell=False,
                    )
                    output = {"method": "docker_restart", "returncode": proc.returncode, "stdout": proc.stdout.strip()}
                else:
                    r = await client.post(f"{demo_api}/_internal/control/reset", headers=headers)
                    r.raise_for_status()
                    output = {"method": "control_plane_reset", "response": r.json()}
            else:
                raise PolicyViolationError(f"Unsupported action key: {action.action_key}")

        execution.status = "executed"
        execution.execution_output = output
        execution.completed_at = datetime.now(timezone.utc)
        incident.status = "verifying"

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_id=executor_user.id,
                actor_type="user",
                action="recovery.executed",
                resource_type="recovery_execution",
                resource_id=execution.id,
                outcome="success",
                details={"action_key": action.action_key, "output": output},
            )
        )
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type="recovery_executed",
                actor=executor_user.email,
                summary=f"Executed recovery '{action.action_key}' on '{execution.target_service}'. Awaiting verification.",
                details=output,
            )
        )
    except Exception as exc:
        execution.status = "failed"
        execution.error_message = str(exc)
        execution.completed_at = datetime.now(timezone.utc)
        incident.status = "failed_recovery"
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_id=executor_user.id,
                actor_type="user",
                action="recovery.failed",
                resource_type="recovery_execution",
                resource_id=execution.id,
                outcome="failed",
                details={"action_key": action.action_key, "error": str(exc)},
            )
        )
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type="recovery_failed",
                actor=executor_user.email,
                summary=f"Recovery '{action.action_key}' failed: {exc}",
                details={"error": str(exc)},
            )
        )

    await db.flush()
    return execution


async def emergency_stop_recovery(
    db: AsyncSession,
    *,
    execution_id: str,
    workspace_id: str,
    user: User,
) -> RecoveryExecution:
    """Cancel a pending/approved/running recovery execution immediately."""
    res = await db.execute(
        select(RecoveryExecution).where(
            RecoveryExecution.id == execution_id,
            RecoveryExecution.workspace_id == workspace_id,
        )
    )
    execution = res.scalar_one_or_none()
    if not execution:
        raise SentinelError("Recovery execution not found", status_code=404, code="not_found")
    if execution.status in ("executed", "failed", "cancelled"):
        return execution

    execution.status = "cancelled"
    execution.completed_at = datetime.now(timezone.utc)
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            actor_id=user.id,
            actor_type="user",
            action="recovery.emergency_stop",
            resource_type="recovery_execution",
            resource_id=execution.id,
            outcome="success",
            details={"action_key": execution.action_key},
        )
    )
    await db.flush()
    return execution
