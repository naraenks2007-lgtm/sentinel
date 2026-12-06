"""Deterministic 3-level risk Safety Policy Engine and Restricted Recovery Executor."""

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
from app.models.assistant import FaultExperiment
from app.models.core import AuditLog, User
from app.models.incidents import Incident, IncidentEvent
from app.models.recovery import ApprovalRecord, RecoveryExecution, RemediationAction
from app.monitoring.collector import _tcp_probe, check_services_health
from app.reports.generator import refresh_all_incident_reports

logger = logging.getLogger(__name__)

ALLOWED_DEMO_TARGETS = {"demo-api", "demo-worker", "demo-postgres", "toxiproxy-gateway"}
CONTAINER_NAME_BY_TARGET = {
    "demo-api": "sentinel-demo-api",
    "demo-worker": "sentinel-demo-worker",
    "demo-postgres": "sentinel-demo-postgres",
}


def is_database_recovery(action_key: str, target_service: str) -> bool:
    """Return True when a remediation targets the PostgreSQL database."""
    return target_service == "demo-postgres" or action_key == "recycle_demo_db_connections"


def verify_developer_db_password(
    developer_password: str | None,
    developer_concern_acknowledged: bool = True,
) -> None:
    """Enforce developer concern + password (default 1234) for database error resolution."""
    settings = get_settings()
    if not developer_concern_acknowledged:
        raise PolicyViolationError(
            "Developer consent is required before resolving database errors.",
            code="developer_password_required",
        )
    if not developer_password or developer_password != settings.DB_RECOVERY_PASSWORD:
        raise PolicyViolationError(
            "Invalid or missing developer password for database recovery.",
            code="developer_password_required",
        )


def evaluate_risk_policy(action: RemediationAction) -> tuple[int, bool, str]:
    """Evaluate 3-level risk policy deterministically.

    Returns (risk_tier, requires_human_approval, policy_decision_label).
    - LEVEL 1 (LOW RISK): Auto-approved/auto-executable only for pre-approved allowlisted demo actions.
    - LEVEL 2 (MEDIUM RISK): Approval by default; automated only under explicit org policy flag.
    - LEVEL 3 (HIGH RISK): Mandatory human approval & safeguards; NEVER autonomous.
    """
    settings = get_settings()
    tier = int(action.risk_tier or (1 if action.risk_level == "low" else (3 if action.risk_level == "high" else 2)))

    if tier == 1:
        if action.auto_approve_policy and not action.requires_approval:
            return 1, False, "auto_approved_level1_demo_allowlist"
        return 1, True, "requires_human_approval_level1"
    if tier == 2:
        if settings.ALLOW_LEVEL2_AUTO_RECOVERY and not action.requires_approval:
            return 2, False, "auto_approved_level2_org_policy"
        return 2, True, "requires_human_approval_level2"
    # Level 3: NEVER autonomous
    return 3, True, "mandatory_human_approval_level3"


async def list_remediation_actions(db: AsyncSession) -> list[RemediationAction]:
    res = await db.execute(select(RemediationAction).order_by(RemediationAction.risk_tier, RemediationAction.action_key))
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
    supporting_evidence: list[dict[str, Any]] | None = None,
) -> RecoveryExecution:
    """Validate proposal against allowlisted action catalog, target allowlist, and 3-level risk policy."""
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

    risk_tier, needs_approval, policy_decision = evaluate_risk_policy(action)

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
        risk_tier=risk_tier,
        supporting_evidence=supporting_evidence or [],
        policy_decision=policy_decision,
        status="pending_approval" if needs_approval else "approved",
    )
    db.add(execution)
    if needs_approval and incident.status not in ("recovery_running", "verifying", "resolved"):
        incident.status = "awaiting_approval"

    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="recovery_proposed",
            actor=proposed_by,
            summary=(
                f"Proposed Level-{risk_tier} ({action.risk_level}) action '{action.action_key}' "
                f"on '{target_service}' [{policy_decision}]."
            ),
            details={
                "action_key": action.action_key,
                "target_service": target_service,
                "risk_tier": risk_tier,
                "policy_decision": policy_decision,
            },
        )
    )
    await db.flush()
    await refresh_all_incident_reports(db, incident=incident, trigger_event="remediation_generated")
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
    if decision == "approved":
        execution.policy_decision = "human_approved"
    else:
        execution.policy_decision = "human_rejected"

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

    inc = (await db.execute(select(Incident).where(Incident.id == execution.incident_id))).scalar_one_or_none()
    if inc:
        await refresh_all_incident_reports(db, incident=inc, trigger_event=f"recovery_{decision}", generated_by=approver.id)
    return execution


async def _run_preconditions(action: RemediationAction, target_service: str) -> dict[str, Any]:
    if target_service not in ALLOWED_DEMO_TARGETS or target_service != action.allowed_target:
        return {"passed": False, "reason": "Target failed allowlist validation"}
    return {"passed": True, "checked": action.preconditions}


async def _restart_allowlisted_container(container_name: str, timeout_seconds: int) -> dict[str, Any]:
    """Restart an explicitly allowlisted demo container via restricted docker-proxy or local bounded CLI."""
    settings = get_settings()
    if container_name not in settings.allowed_docker_containers:
        raise PolicyViolationError(f"Container '{container_name}' is not in DOCKER_ALLOWED_CONTAINERS.")

    if settings.DOCKER_PROXY_URL:
        proxy = settings.DOCKER_PROXY_URL.rstrip("/")
        async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
            resp = await client.post(f"{proxy}/containers/{container_name}/restart", params={"t": 5})
            resp.raise_for_status()
            return {"method": "docker_socket_proxy_restart", "container": container_name, "status_code": resp.status_code}

    proc = await asyncio.to_thread(
        subprocess.run,
        ["docker", "restart", container_name],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        shell=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"docker restart exited {proc.returncode}: {proc.stderr.strip()}")
    return {"method": "docker_cli_restart", "container": container_name, "stdout": proc.stdout.strip()}


async def _clear_toxiproxy_toxics(client: httpx.AsyncClient, toxiproxy_url: str) -> bool:
    """Best-effort removal of active Toxiproxy toxics on demo_api."""
    try:
        tox_base = toxiproxy_url.rstrip("/")
        tox_resp = await client.get(f"{tox_base}/proxies/demo_api/toxics")
        if tox_resp.status_code == 200:
            for toxic in tox_resp.json():
                await client.delete(f"{tox_base}/proxies/demo_api/toxics/{toxic['name']}")
            return True
    except Exception:
        pass
    return False


async def _wait_for_service_health(
    client: httpx.AsyncClient, service_url: str, timeout_seconds: float = 12.0
) -> bool:
    """Poll a restarted container's /health endpoint until ready or timeout."""
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    health_url = f"{service_url.rstrip('/')}/health"
    while asyncio.get_running_loop().time() < deadline:
        try:
            resp = await client.get(health_url, timeout=2.0)
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        await asyncio.sleep(0.5)
    return False


async def _wait_for_tcp_and_db_health(
    client: httpx.AsyncClient,
    host: str,
    port: int,
    demo_api_url: str,
    timeout_seconds: float = 15.0,
) -> dict[str, bool]:
    """Wait until PostgreSQL TCP socket and Demo API /health/db both report ready."""
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    tcp_ok = False
    db_ok = False
    health_db_url = f"{demo_api_url.rstrip('/')}/health/db"
    while asyncio.get_running_loop().time() < deadline:
        if not tcp_ok:
            tcp_ok = await _tcp_probe(host, port, timeout=1.5)
        if tcp_ok:
            try:
                resp = await client.get(health_db_url, timeout=2.0)
                if resp.status_code == 200:
                    db_ok = True
                    break
            except Exception:
                pass
        await asyncio.sleep(0.5)
    return {"tcp_ready": tcp_ok, "db_health_ready": db_ok}


async def _post_demo_control(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], target_label: str
) -> dict[str, Any]:
    """POST to an isolated demo control endpoint with a clear message if container is unreachable."""
    try:
        r = await client.post(url, headers=headers)
        r.raise_for_status()
        return r.json()
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise RuntimeError(
            f"Cannot reach {target_label} ({url}): container appears stopped or DNS unresolved ({exc}). "
            f"Propose and approve 'restart_{target_label.replace('-', '_')}' to bring it back online."
        ) from exc


async def execute_approved_recovery(
    db: AsyncSession,
    *,
    execution_id: str,
    workspace_id: str,
    executor_user: User | None = None,
    system_actor: str | None = None,
    developer_password: str | None = None,
    developer_concern_acknowledged: bool = False,
) -> RecoveryExecution:
    """Execute a policy-validated recovery action with timeout, concurrency guard, and audit logging.

    NOTE: Execution does NOT mark an incident resolved; independent verification is required.
    """
    settings = get_settings()
    actor_label = executor_user.email if executor_user else (system_actor or "level1_policy_engine")
    actor_id = executor_user.id if executor_user else None

    res = await db.execute(
        select(RecoveryExecution).where(
            RecoveryExecution.id == execution_id,
            RecoveryExecution.workspace_id == workspace_id,
        )
    )
    execution = res.scalar_one_or_none()
    if not execution:
        raise SentinelError("Recovery execution not found", status_code=404, code="not_found")

    if execution.status == "running":
        raise SentinelError("Recovery execution is already running (duplicate execution blocked).", status_code=409, code="already_running")

    act_res = await db.execute(
        select(RemediationAction).where(RemediationAction.id == execution.action_id)
    )
    action = act_res.scalar_one_or_none()
    if not action or not action.is_enabled:
        raise PolicyViolationError("Remediation action is disabled or missing from registry.")

    risk_tier, needs_approval, _ = evaluate_risk_policy(action)
    if execution.status != "approved":
        raise PolicyViolationError(
            f"Recovery execution '{execution.id}' is '{execution.status}' and is not approved for execution."
        )

    # Level 3 (or Level 2 when approval required) MUST have a human ApprovalRecord,
    # unless Level 2 is executed by the workspace's enabled AUTO_HEAL_ON_INCIDENT engine.
    auto_heal_l2 = (
        risk_tier == 2
        and system_actor == "auto_heal_engine"
        and settings.AUTO_HEAL_ON_INCIDENT
    )
    if (needs_approval and not auto_heal_l2) or risk_tier == 3:
        app_res = await db.execute(
            select(ApprovalRecord).where(
                ApprovalRecord.recovery_execution_id == execution.id,
                ApprovalRecord.decision == "approved",
            )
        )
        if not app_res.scalar_one_or_none():
            raise PolicyViolationError("Missing verified human ApprovalRecord for Level 2/3 action.")

    if is_database_recovery(action.action_key, execution.target_service) and settings.DB_RECOVERY_PASSWORD_ENABLED:
        if system_actor == "auto_heal_engine":
            raise PolicyViolationError(
                "Database recovery requires explicit developer consent and password.",
                code="developer_password_required",
            )
        verify_developer_db_password(
            developer_password,
            developer_concern_acknowledged=developer_concern_acknowledged or (developer_password is not None),
        )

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
                try:
                    r = await client.get(f"{demo_api}/health")
                    output = {"status_code": r.status_code, "body": r.json() if r.content else {}}
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    raise RuntimeError(
                        f"Cannot reach demo-api ({demo_api}/health): container appears stopped ({exc}). "
                        "Use 'restart_demo_api' to bring the container back online."
                    ) from exc
            elif action.action_key == "disable_faulty_feature_flag":
                output = await _post_demo_control(
                    client, f"{demo_api}/_internal/control/feature-flag/disable", headers, "demo-api"
                )
            elif action.action_key in ("restore_demo_config", "revert_seeded_config_change"):
                tox_cleared = await _clear_toxiproxy_toxics(client, settings.TOXIPROXY_URL)
                output = await _post_demo_control(
                    client, f"{demo_api}/_internal/control/reset", headers, "demo-api"
                )
                output["toxiproxy_cleared"] = tox_cleared
            elif action.action_key == "recycle_demo_db_connections":
                tox_cleared = await _clear_toxiproxy_toxics(client, settings.TOXIPROXY_URL)
                pg_restart_info: dict[str, Any] | None = None
                if settings.ENABLE_DOCKER_RECOVERY:
                    pg_tcp_up = await _tcp_probe(
                        settings.DEMO_POSTGRES_HOST, settings.DEMO_POSTGRES_PORT, timeout=2.0
                    )
                    if not pg_tcp_up:
                        pg_restart_info = await _restart_allowlisted_container(
                            "sentinel-demo-postgres", action.timeout_seconds
                        )
                        pg_restart_info.update(
                            await _wait_for_tcp_and_db_health(
                                client,
                                settings.DEMO_POSTGRES_HOST,
                                settings.DEMO_POSTGRES_PORT,
                                demo_api,
                                timeout_seconds=min(15.0, float(action.timeout_seconds)),
                            )
                        )
                output = await _post_demo_control(
                    client, f"{demo_api}/_internal/control/reset", headers, "demo-api"
                )
                output["toxiproxy_cleared"] = tox_cleared
                if pg_restart_info is not None:
                    output["postgres_container_recovery"] = pg_restart_info
            elif action.action_key == "restart_demo_worker":
                if settings.ENABLE_DOCKER_RECOVERY:
                    output = await _restart_allowlisted_container("sentinel-demo-worker", action.timeout_seconds)
                    output["health_ready"] = await _wait_for_service_health(
                        client, demo_worker, timeout_seconds=min(12.0, float(action.timeout_seconds))
                    )
                else:
                    resp_json = await _post_demo_control(
                        client, f"{demo_worker}/_internal/control/reset", headers, "demo-worker"
                    )
                    output = {"method": "control_plane_reset", "response": resp_json}
            elif action.action_key == "restart_demo_api":
                tox_cleared = await _clear_toxiproxy_toxics(client, settings.TOXIPROXY_URL)
                if settings.ENABLE_DOCKER_RECOVERY:
                    output = await _restart_allowlisted_container("sentinel-demo-api", action.timeout_seconds)
                    output["toxiproxy_cleared"] = tox_cleared
                    output["health_ready"] = await _wait_for_service_health(
                        client, demo_api, timeout_seconds=min(15.0, float(action.timeout_seconds))
                    )
                else:
                    resp_json = await _post_demo_control(
                        client, f"{demo_api}/_internal/control/reset", headers, "demo-api"
                    )
                    output = {"method": "control_plane_reset", "toxiproxy_cleared": tox_cleared, "response": resp_json}
            else:
                raise PolicyViolationError(f"Unsupported action key: {action.action_key}")

        now = datetime.now(timezone.utc)
        execution.status = "executed"
        execution.execution_output = output
        execution.completed_at = now
        # Keep execution and verification cleanly separated: mark verification PENDING!
        incident.verification_status = "PENDING"
        incident.status = "verifying"

        # Stop any active simulated fault experiments in the workspace once recovery succeeds
        running_exps = (
            await db.execute(
                select(FaultExperiment).where(
                    FaultExperiment.workspace_id == workspace_id,
                    FaultExperiment.status == "running",
                )
            )
        ).scalars().all()
        for exp in running_exps:
            exp.status = "stopped"
            exp.ended_at = now

        await check_services_health(db, workspace_id)

        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_id=actor_id,
                actor_type="user" if executor_user else "policy_engine",
                action="recovery.executed",
                resource_type="recovery_execution",
                resource_id=execution.id,
                outcome="success",
                details={"action_key": action.action_key, "risk_tier": risk_tier, "output": output},
            )
        )
        db.add(
            IncidentEvent(
                incident_id=incident.id,
                event_type="recovery_executed",
                actor=actor_label,
                summary=f"Executed recovery '{action.action_key}' on '{execution.target_service}'. Verification is now PENDING.",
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
                actor_id=actor_id,
                actor_type="user" if executor_user else "policy_engine",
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
                actor=actor_label,
                summary=f"Recovery '{action.action_key}' failed: {exc}",
                details={"error": str(exc)},
            )
        )

    await db.flush()
    await refresh_all_incident_reports(db, incident=incident, trigger_event="recovery_executed", generated_by=actor_id)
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
