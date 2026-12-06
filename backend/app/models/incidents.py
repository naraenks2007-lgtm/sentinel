"""Incident lifecycle, timeline events, multi-agent investigations, hypotheses, and evidence."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, new_uuid, utc_now


class Incident(Base, TimestampMixin):
    __tablename__ = "incidents"
    __table_args__ = (Index("ix_incidents_workspace_status", "workspace_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    primary_service_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("services.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    severity: Mapped[str] = mapped_column(String(24), default="high", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="detected", nullable=False)
    affected_services: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    provenance: Mapped[str] = mapped_column(String(24), default="real", nullable=False)  # real | simulated
    experiment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    detection_source: Mapped[str] = mapped_column(String(48), default="anomaly_engine", nullable=False)
    first_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    root_cause_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    acknowledged_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), default="NOT_STARTED", nullable=False)


class IncidentEvent(Base):
    __tablename__ = "incident_events"
    __table_args__ = (Index("ix_incident_events_inc_time", "incident_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(80), default="system", nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class InvestigationSession(Base, TimestampMixin):
    __tablename__ = "investigation_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    triggered_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    provider_used: Mapped[str | None] = mapped_column(String(48), nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    abstained: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    missing_evidence: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    coordinator_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    backtracking_graph: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class AgentFinding(Base, TimestampMixin):
    __tablename__ = "agent_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("investigation_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    findings: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    possible_explanations: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    missing_evidence: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    provider_used: Mapped[str | None] = mapped_column(String(48), nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(120), nullable=True)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    raw_structured_output: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class RootCauseHypothesis(Base, TimestampMixin):
    __tablename__ = "root_cause_hypotheses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("investigation_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rank: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    suspected_service: Mapped[str | None] = mapped_column(String(80), nullable=True)
    confidence_label: Mapped[str] = mapped_column(String(32), default="low", nullable=False)
    calibration_status: Mapped[str] = mapped_column(String(32), default="uncalibrated", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="proposed", nullable=False)
    supporting_evidence: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    contradictory_evidence: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    unverified_assumptions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    recommended_action_id: Mapped[str | None] = mapped_column(String(80), nullable=True)


class EvidenceReference(Base):
    __tablename__ = "evidence_references"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("investigation_sessions.id", ondelete="CASCADE"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(48), nullable=False)  # prometheus | loki | otel | hindsight | healthcheck
    reference_key: Mapped[str] = mapped_column(String(255), nullable=False)
    observation: Mapped[str] = mapped_column(Text, nullable=False)
    provenance: Mapped[str] = mapped_column(String(24), default="real", nullable=False)
    verified_by_backend: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_snippet: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
