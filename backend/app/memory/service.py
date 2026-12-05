"""Contextual memory orchestrator combining Hindsight API with PostgreSQL fallback."""

from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.hindsight_client import HindsightClient
from app.models.assistant import MemoryOperation
from app.models.core import Workspace
from app.models.incidents import Incident


class MemoryService:
    """Manages persistent Hindsight recall/retain operations with PostgreSQL fallback & tracking."""

    def __init__(self) -> None:
        self.client = HindsightClient()

    async def _log_op(
        self,
        db: AsyncSession,
        *,
        workspace_id: str,
        op_type: str,
        status: str,
        bank_id: str,
        query_or_context: str,
        items_count: int = 0,
        latency_ms: int = 0,
        error_detail: str | None = None,
    ) -> None:
        db.add(
            MemoryOperation(
                workspace_id=workspace_id,
                operation_type=op_type,
                status=status,
                bank_id=bank_id,
                query_or_context=query_or_context[:500],
                items_count=items_count,
                latency_ms=latency_ms,
                error_detail=error_detail,
            )
        )
        await db.flush()

    async def recall_similar_incidents(
        self,
        db: AsyncSession,
        workspace: Workspace,
        query: str,
    ) -> dict[str, Any]:
        """Query Hindsight for relevant memories and also query PostgreSQL historical incidents."""
        bank_id = workspace.hindsight_bank_id
        hs_res = await self.client.recall(bank_id=bank_id, query=query, budget="mid")

        op_status = "success" if hs_res.status == "success" else "degraded"
        await self._log_op(
            db,
            workspace_id=workspace.id,
            op_type="recall",
            status=op_status,
            bank_id=bank_id,
            query_or_context=query,
            items_count=len(hs_res.items),
            latency_ms=hs_res.latency_ms,
            error_detail=hs_res.error,
        )

        # Always complement with authoritative PostgreSQL historical resolved incidents
        pg_res = await db.execute(
            select(Incident)
            .where(
                Incident.workspace_id == workspace.id,
                Incident.status == "resolved",
            )
            .order_by(desc(Incident.resolved_at))
            .limit(8)
        )
        pg_incidents = [
            {
                "incident_code": inc.incident_code,
                "title": inc.title,
                "severity": inc.severity,
                "affected_services": inc.affected_services,
                "root_cause_summary": inc.root_cause_summary,
                "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
                "source": "postgresql",
            }
            for inc in pg_res.scalars().all()
        ]

        return {
            "hindsight_status": hs_res.status,
            "hindsight_error": hs_res.error,
            "hindsight_memories": hs_res.items,
            "postgresql_historical_incidents": pg_incidents,
        }

    async def retain_incident_knowledge(
        self,
        db: AsyncSession,
        workspace: Workspace,
        *,
        incident: Incident,
        root_cause: str,
        resolution_action: str,
        verification_outcome: str,
    ) -> dict[str, Any]:
        """Persist validated incident knowledge to Hindsight after resolution."""
        content = (
            f"Incident {incident.incident_code} ({incident.title}) affecting "
            f"{', '.join(incident.affected_services or [])}. "
            f"Validated root cause: {root_cause}. "
            f"Recovery action executed: {resolution_action}. "
            f"Verification outcome: {verification_outcome}."
        )
        res = await self.client.retain(
            bank_id=workspace.hindsight_bank_id,
            content=content,
            context=f"workspace={workspace.slug} incident={incident.incident_code}",
            metadata={
                "incident_code": incident.incident_code,
                "severity": incident.severity,
                "verification_outcome": verification_outcome,
            },
            tags=["incident", "resolution", workspace.slug],
            document_id=f"incident-{incident.incident_code}",
        )
        op_status = "success" if res.status == "success" else "degraded"
        await self._log_op(
            db,
            workspace_id=workspace.id,
            op_type="retain",
            status=op_status,
            bank_id=workspace.hindsight_bank_id,
            query_or_context=f"Retain {incident.incident_code}",
            items_count=1 if res.status == "success" else 0,
            latency_ms=res.latency_ms,
            error_detail=res.error,
        )
        return {
            "retained": res.status == "success",
            "status": res.status,
            "error": res.error,
        }

    async def retain_copilot_correction_or_fact(
        self,
        db: AsyncSession,
        workspace: Workspace,
        *,
        content: str,
        user_id: str,
    ) -> dict[str, Any]:
        """Store durable user correction or operational preference in Hindsight."""
        res = await self.client.retain(
            bank_id=workspace.hindsight_bank_id,
            content=content,
            context=f"copilot_user={user_id} workspace={workspace.slug}",
            tags=["copilot", "operational_note", workspace.slug],
        )
        op_status = "success" if res.status == "success" else "degraded"
        await self._log_op(
            db,
            workspace_id=workspace.id,
            op_type="retain",
            status=op_status,
            bank_id=workspace.hindsight_bank_id,
            query_or_context=content[:200],
            items_count=1 if res.status == "success" else 0,
            latency_ms=res.latency_ms,
            error_detail=res.error,
        )
        return {"retained": res.status == "success", "status": res.status, "error": res.error}

    async def get_status(self, db: AsyncSession, workspace: Workspace) -> dict[str, Any]:
        health = await self.client.check_health(workspace.hindsight_bank_id)
        recent_ops_res = await db.execute(
            select(MemoryOperation)
            .where(MemoryOperation.workspace_id == workspace.id)
            .order_by(desc(MemoryOperation.created_at))
            .limit(10)
        )
        recent_ops = [
            {
                "id": op.id,
                "operation_type": op.operation_type,
                "status": op.status,
                "latency_ms": op.latency_ms,
                "error_detail": op.error_detail,
                "created_at": op.created_at.isoformat(),
            }
            for op in recent_ops_res.scalars().all()
        ]
        return {
            "configured": self.client.is_configured(),
            "status": health.status,
            "bank_id": workspace.hindsight_bank_id,
            "latency_ms": health.latency_ms,
            "error": health.error,
            "recent_operations": recent_ops,
            "note": "Hindsight provides contextual memory; it does not retrain LLM weights.",
        }
