"""Idempotent seed data for default workspace, demo services, dependencies, telemetry sources, and remediation catalog."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.core import User, Workspace, WorkspaceMember
from app.models.recovery import RemediationAction
from app.models.telemetry import Service, ServiceDependency, TelemetrySource


DEFAULT_WORKSPACE_SLUG = "sentinel-demo"

DEMO_SERVICES = [
    {
        "slug": "demo-frontend",
        "name": "Demo Storefront UI",
        "service_type": "frontend",
        "owner": "web-platform",
        "health_endpoint": None,
        "version": "1.0.0",
        "metadata_json": {"tier": "edge", "description": "User-facing web client calling Demo API"},
    },
    {
        "slug": "toxiproxy-gateway",
        "name": "Toxiproxy Network Gateway",
        "service_type": "gateway",
        "owner": "platform-infra",
        "health_endpoint": "{TOXIPROXY_URL}/version",
        "version": "2.9.0",
        "metadata_json": {"tier": "gateway", "description": "Controllable network proxy for demo traffic"},
    },
    {
        "slug": "demo-api",
        "name": "Demo Orders API",
        "service_type": "api",
        "owner": "core-backend",
        "health_endpoint": "{DEMO_API_URL}/health",
        "version": "1.2.0",
        "metadata_json": {"tier": "backend", "description": "Isolated FastAPI demo application"},
    },
    {
        "slug": "demo-worker",
        "name": "Demo Fulfillment Worker",
        "service_type": "worker",
        "owner": "core-backend",
        "health_endpoint": "{DEMO_WORKER_URL}/health",
        "version": "1.2.0",
        "metadata_json": {"tier": "worker", "description": "Async job processor for demo orders"},
    },
    {
        "slug": "demo-postgres",
        "name": "Demo PostgreSQL Database",
        "service_type": "database",
        "owner": "data-platform",
        "health_endpoint": "tcp://{DEMO_POSTGRES_HOST}:{DEMO_POSTGRES_PORT}",
        "version": "16",
        "metadata_json": {"tier": "data", "description": "Primary relational datastore for Demo API"},
    },
]

DEMO_EDGES = [
    ("demo-frontend", "toxiproxy-gateway", "http", "high"),
    ("toxiproxy-gateway", "demo-api", "http", "critical"),
    ("demo-api", "demo-postgres", "postgresql", "critical"),
    ("demo-api", "demo-worker", "queue", "medium"),
    ("demo-worker", "demo-postgres", "postgresql", "high"),
]

ALLOWLISTED_ACTIONS = [
    {
        "action_key": "run_demo_health_check",
        "name": "Run Bounded Demo Health Check",
        "description": "Execute a read-only bounded health check against Demo API, Worker, and DB readiness.",
        "allowed_target": "demo-api",
        "risk_level": "low",
        "risk_tier": 1,
        "required_role": "viewer",
        "requires_approval": False,
        "auto_approve_policy": True,
        "timeout_seconds": 15,
        "preconditions": ["target_in_demo_allowlist"],
        "rollback_notes": "Read-only diagnostic check; no state mutation.",
    },
    {
        "action_key": "disable_faulty_feature_flag",
        "name": "Disable Simulated Faulty Feature Flag",
        "description": "Turn off the simulated buggy checkout/latency feature flag on Demo API.",
        "allowed_target": "demo-api",
        "risk_level": "low",
        "risk_tier": 1,
        "required_role": "operator",
        "requires_approval": False,
        "auto_approve_policy": True,
        "timeout_seconds": 20,
        "preconditions": ["target_in_demo_allowlist", "demo_api_reachable_or_controllable"],
        "rollback_notes": "Feature flag state can be re-enabled in Fault Injection Lab.",
    },
    {
        "action_key": "restore_demo_config",
        "name": "Restore Known-Good Demo Configuration",
        "description": "Reset Demo API latency, error-rate, DB pool, and feature-flag settings to safe defaults.",
        "allowed_target": "demo-api",
        "risk_level": "low",
        "risk_tier": 1,
        "required_role": "operator",
        "requires_approval": False,
        "auto_approve_policy": True,
        "timeout_seconds": 25,
        "preconditions": ["target_in_demo_allowlist"],
        "rollback_notes": "Previous fault parameters are preserved in fault_experiments table.",
    },
    {
        "action_key": "revert_seeded_config_change",
        "name": "Revert Seeded Demo Config Change",
        "description": "Revert the most recent configuration mutation (e.g., aggressive pool limit or toxiproxy fault).",
        "allowed_target": "demo-api",
        "risk_level": "medium",
        "risk_tier": 2,
        "required_role": "operator",
        "requires_approval": True,
        "auto_approve_policy": False,
        "timeout_seconds": 25,
        "preconditions": ["target_in_demo_allowlist"],
        "rollback_notes": "Restores prior config snapshot.",
    },
    {
        "action_key": "restart_demo_worker",
        "name": "Restart Demo Worker Process",
        "description": "Perform a controlled reset/restart of the isolated Demo Fulfillment Worker.",
        "allowed_target": "demo-worker",
        "risk_level": "medium",
        "risk_tier": 2,
        "required_role": "operator",
        "requires_approval": True,
        "auto_approve_policy": False,
        "timeout_seconds": 45,
        "preconditions": ["target_in_demo_allowlist"],
        "rollback_notes": "In-flight demo jobs are re-queued cleanly.",
    },
    {
        "action_key": "restart_demo_api",
        "name": "Restart Demo API Service",
        "description": "Perform a controlled restart/recycle of the isolated Demo API container or process state.",
        "allowed_target": "demo-api",
        "risk_level": "medium",
        "risk_tier": 2,
        "required_role": "operator",
        "requires_approval": True,
        "auto_approve_policy": False,
        "timeout_seconds": 45,
        "preconditions": ["target_in_demo_allowlist"],
        "rollback_notes": "Service resets to clean startup configuration.",
    },
    {
        "action_key": "recycle_demo_db_connections",
        "name": "Recycle Demo PostgreSQL Connection Pool (High Risk)",
        "description": "Reset Demo API database pool and verify Demo PostgreSQL readiness. Requires mandatory human approval.",
        "allowed_target": "demo-postgres",
        "risk_level": "high",
        "risk_tier": 3,
        "required_role": "operator",
        "requires_approval": True,
        "auto_approve_policy": False,
        "timeout_seconds": 45,
        "preconditions": ["target_in_demo_allowlist", "human_approval_verified"],
        "rollback_notes": "Connections automatically re-establish on next query.",
    },
]


async def ensure_seed_data(db: AsyncSession) -> Workspace:
    """Create default workspace, admin/operator users, demo topology, telemetry sources, and action registry."""
    settings = get_settings()

    res = await db.execute(select(Workspace).where(Workspace.slug == DEFAULT_WORKSPACE_SLUG))
    workspace = res.scalar_one_or_none()
    if not workspace:
        workspace = Workspace(
            slug=DEFAULT_WORKSPACE_SLUG,
            name="Sentinel Demo Workspace",
            description="Isolated demonstration environment for incident investigation and controlled self-healing.",
            environment="demo",
            hindsight_bank_id=settings.HINDSIGHT_BANK_ID,
        )
        db.add(workspace)
        await db.flush()

    # Seed default admin and operator accounts if none exist
    admin_email = "admin@sentinel.local"
    res = await db.execute(select(User).where(User.email == admin_email))
    admin_user = res.scalar_one_or_none()
    if not admin_user:
        admin_user = User(
            email=admin_email,
            full_name="Sentinel Admin",
            hashed_password=hash_password("SentinelAdmin!2026"),
            role="admin",
            default_workspace_id=workspace.id,
        )
        db.add(admin_user)
        await db.flush()
        db.add(WorkspaceMember(workspace_id=workspace.id, user_id=admin_user.id, role="admin"))

    op_email = "operator@sentinel.local"
    res = await db.execute(select(User).where(User.email == op_email))
    op_user = res.scalar_one_or_none()
    if not op_user:
        op_user = User(
            email=op_email,
            full_name="On-Call Operator",
            hashed_password=hash_password("SentinelOps!2026"),
            role="operator",
            default_workspace_id=workspace.id,
        )
        db.add(op_user)
        await db.flush()
        db.add(WorkspaceMember(workspace_id=workspace.id, user_id=op_user.id, role="operator"))

    # Services
    service_map: dict[str, Service] = {}
    for svc_def in DEMO_SERVICES:
        res = await db.execute(
            select(Service).where(Service.workspace_id == workspace.id, Service.slug == svc_def["slug"])
        )
        svc = res.scalar_one_or_none()
        endpoint = svc_def["health_endpoint"]
        if endpoint:
            endpoint = endpoint.format(
                DEMO_API_URL=settings.DEMO_API_URL.rstrip("/"),
                DEMO_WORKER_URL=settings.DEMO_WORKER_URL.rstrip("/"),
                TOXIPROXY_URL=settings.TOXIPROXY_URL.rstrip("/"),
                DEMO_POSTGRES_HOST=settings.DEMO_POSTGRES_HOST,
                DEMO_POSTGRES_PORT=settings.DEMO_POSTGRES_PORT,
            )
        if not svc:
            svc = Service(
                workspace_id=workspace.id,
                slug=svc_def["slug"],
                name=svc_def["name"],
                service_type=svc_def["service_type"],
                environment="demo",
                owner=svc_def["owner"],
                health_endpoint=endpoint,
                status="unknown",
                version=svc_def["version"],
                metadata_json=svc_def["metadata_json"],
            )
            db.add(svc)
            await db.flush()
        elif svc.slug == "demo-postgres" and endpoint and svc.health_endpoint != endpoint:
            svc.health_endpoint = endpoint
        service_map[svc.slug] = svc

    # Dependencies
    for src_slug, tgt_slug, dep_type, criticality in DEMO_EDGES:
        src = service_map[src_slug]
        tgt = service_map[tgt_slug]
        res = await db.execute(
            select(ServiceDependency).where(
                ServiceDependency.workspace_id == workspace.id,
                ServiceDependency.source_service_id == src.id,
                ServiceDependency.target_service_id == tgt.id,
            )
        )
        if not res.scalar_one_or_none():
            db.add(
                ServiceDependency(
                    workspace_id=workspace.id,
                    source_service_id=src.id,
                    target_service_id=tgt.id,
                    dependency_type=dep_type,
                    criticality=criticality,
                )
            )

    # Telemetry sources
    sources = [
        ("Prometheus Metrics", "prometheus", settings.PROMETHEUS_URL),
        ("Loki Log Aggregation", "loki", settings.LOKI_URL),
        ("OpenTelemetry / Tempo", "otel", settings.TEMPO_URL),
        ("Demo App Health", "demo", settings.DEMO_API_URL),
    ]
    for name, src_type, url in sources:
        res = await db.execute(
            select(TelemetrySource).where(
                TelemetrySource.workspace_id == workspace.id,
                TelemetrySource.source_type == src_type,
            )
        )
        if not res.scalar_one_or_none():
            db.add(
                TelemetrySource(
                    workspace_id=workspace.id,
                    name=name,
                    source_type=src_type,
                    endpoint_url=url,
                    status="unknown",
                )
            )

    # Allowlisted Remediation Actions
    for act_def in ALLOWLISTED_ACTIONS:
        res = await db.execute(
            select(RemediationAction).where(RemediationAction.action_key == act_def["action_key"])
        )
        existing_act = res.scalar_one_or_none()
        if not existing_act:
            db.add(RemediationAction(**act_def))
        else:
            existing_act.risk_level = act_def["risk_level"]
            existing_act.risk_tier = act_def["risk_tier"]
            existing_act.requires_approval = act_def["requires_approval"]
            existing_act.auto_approve_policy = act_def["auto_approve_policy"]
            existing_act.allowed_target = act_def["allowed_target"]
            existing_act.description = act_def["description"]

    await db.flush()
    return workspace
