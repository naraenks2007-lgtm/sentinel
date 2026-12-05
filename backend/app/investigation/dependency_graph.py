"""Service dependency graph queries and evidence-backed failure backtracking."""

from collections import defaultdict, deque
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.telemetry_clients import get_buffered_spans
from app.models.incidents import Incident
from app.models.telemetry import Alert, Service, ServiceDependency


async def get_workspace_dependency_graph(db: AsyncSession, workspace_id: str) -> dict[str, Any]:
    """Return all service nodes and directed dependency edges for a workspace."""
    svc_res = await db.execute(select(Service).where(Service.workspace_id == workspace_id))
    services = list(svc_res.scalars().all())
    svc_map = {s.id: s for s in services}

    edge_res = await db.execute(
        select(ServiceDependency).where(ServiceDependency.workspace_id == workspace_id)
    )
    edges = list(edge_res.scalars().all())

    return {
        "nodes": [
            {
                "id": s.id,
                "slug": s.slug,
                "name": s.name,
                "service_type": s.service_type,
                "status": s.status,
                "owner": s.owner,
                "version": s.version,
                "last_checked_at": s.last_checked_at.isoformat() if s.last_checked_at else None,
            }
            for s in services
        ],
        "edges": [
            {
                "id": e.id,
                "source_service_id": e.source_service_id,
                "target_service_id": e.target_service_id,
                "source_slug": svc_map[e.source_service_id].slug if e.source_service_id in svc_map else "",
                "target_slug": svc_map[e.target_service_id].slug if e.target_service_id in svc_map else "",
                "dependency_type": e.dependency_type,
                "criticality": e.criticality,
            }
            for e in edges
        ],
    }


async def backtrack_incident_dependencies(
    db: AsyncSession,
    workspace_id: str,
    incident: Incident,
) -> dict[str, Any]:
    """Traverse downstream dependencies and upstream callers from the affected service(s)
    using real timestamps, health states, alerts, and trace spans.

    Does NOT automatically equate earliest timestamp with root cause; instead ranks suspected
    origins by direct failure evidence + dependency depth.
    """
    graph = await get_workspace_dependency_graph(db, workspace_id)
    nodes_by_slug = {n["slug"]: n for n in graph["nodes"]}
    nodes_by_id = {n["id"]: n for n in graph["nodes"]}

    downstream_adj: dict[str, list[str]] = defaultdict(list)
    upstream_adj: dict[str, list[str]] = defaultdict(list)
    for edge in graph["edges"]:
        s_slug = edge["source_slug"]
        t_slug = edge["target_slug"]
        if s_slug and t_slug:
            downstream_adj[s_slug].append(t_slug)
            upstream_adj[t_slug].append(s_slug)

    start_slugs = list(incident.affected_services or [])
    if incident.primary_service_id and incident.primary_service_id in nodes_by_id:
        p_slug = nodes_by_id[incident.primary_service_id]["slug"]
        if p_slug not in start_slugs:
            start_slugs.insert(0, p_slug)

    # BFS downstream (what the affected service depends on) & upstream (callers impacted)
    downstream_visited: list[str] = []
    q = deque(start_slugs)
    seen = set(start_slugs)
    while q:
        curr = q.popleft()
        for nxt in downstream_adj.get(curr, []):
            if nxt not in seen:
                seen.add(nxt)
                downstream_visited.append(nxt)
                q.append(nxt)

    upstream_visited: list[str] = []
    uq = deque(start_slugs)
    useen = set(start_slugs)
    while uq:
        curr = uq.popleft()
        for prev in upstream_adj.get(curr, []):
            if prev not in useen:
                useen.add(prev)
                upstream_visited.append(prev)
                uq.append(prev)

    # Gather alerts and spans per service
    alert_res = await db.execute(
        select(Alert).where(Alert.incident_id == incident.id).order_by(Alert.detected_at.asc())
    )
    alerts = list(alert_res.scalars().all())

    alerts_by_slug: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in alerts:
        slug = nodes_by_id[a.service_id]["slug"] if a.service_id and a.service_id in nodes_by_id else "unknown"
        alerts_by_slug[slug].append(
            {
                "metric_name": a.metric_name,
                "observed_value": a.observed_value,
                "severity": a.severity,
                "detected_at": a.detected_at.isoformat(),
                "message": a.message,
            }
        )

    # Check trace spans for slow/failed dependencies
    spans = get_buffered_spans(limit=100)
    span_errors_by_svc: dict[str, int] = defaultdict(int)
    slow_spans_by_svc: dict[str, float] = {}
    for sp in spans:
        s_name = sp.get("service_name", "")
        if sp.get("status") == "ERROR" or int(sp.get("status_code", 200)) >= 500:
            span_errors_by_svc[s_name] += 1
        dur = float(sp.get("duration_ms", 0.0))
        if dur > slow_spans_by_svc.get(s_name, 0.0):
            slow_spans_by_svc[s_name] = dur

    # Score candidate failure origins deterministically based on direct failure signals
    candidate_origins: list[dict[str, Any]] = []
    relevant_slugs = list(dict.fromkeys(start_slugs + downstream_visited + upstream_visited))
    for slug in relevant_slugs:
        node = nodes_by_slug.get(slug)
        if not node:
            continue
        svc_alerts = alerts_by_slug.get(slug, [])
        err_spans = span_errors_by_svc.get(slug, 0)
        max_span_ms = slow_spans_by_svc.get(slug, 0.0)
        score = 0
        reasons: list[str] = []
        if node["status"] == "down":
            score += 50
            reasons.append("Service health check reports DOWN")
        elif node["status"] == "degraded":
            score += 30
            reasons.append("Service health check reports DEGRADED")
        if svc_alerts:
            score += 20 + 5 * len(svc_alerts)
            reasons.append(f"{len(svc_alerts)} active alert(s)")
        if err_spans > 0:
            score += 15
            reasons.append(f"{err_spans} error span(s) in recent traces")
        if max_span_ms >= 500.0:
            score += 10
            reasons.append(f"Slow trace span ({max_span_ms:.1f}ms)")
        # Deeper downstream failing dependency is weighted higher as root cause vs caller symptom
        if slug in downstream_visited and (node["status"] in ("down", "degraded") or svc_alerts):
            score += 20
            reasons.append("Downstream dependency showing direct failure signals")

        earliest_ts = svc_alerts[0]["detected_at"] if svc_alerts else None
        candidate_origins.append(
            {
                "service_slug": slug,
                "service_name": node["name"],
                "status": node["status"],
                "role_in_path": (
                    "downstream_dependency"
                    if slug in downstream_visited
                    else ("upstream_caller" if slug in upstream_visited else "affected_entry")
                ),
                "evidence_score": score,
                "earliest_alert_at": earliest_ts,
                "reasons": reasons,
            }
        )

    candidate_origins.sort(key=lambda x: x["evidence_score"], reverse=True)
    suspected_origin = candidate_origins[0] if candidate_origins and candidate_origins[0]["evidence_score"] > 0 else None

    return {
        "affected_services": start_slugs,
        "upstream_callers": upstream_visited,
        "downstream_dependencies": downstream_visited,
        "suspected_origin": suspected_origin,
        "candidates": candidate_origins,
        "graph": graph,
    }
