"""Controlled remediation catalog, human approvals, recovery executions, and verification."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, new_uuid, utc_now


class RemediationAction(Base, TimestampMixin):
    """Allowlisted deterministic recovery action registry."""

    __tablename__ = "remediation_actions"
    __table_args__ = (UniqueConstraint("action_key", name="uq_remediation_action_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    action_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    allowed_target: Mapped[str] = mapped_column(String(80), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(24), default="low", nullable=False)
    risk_tier: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    required_role: Mapped[str] = mapped_column(String(32), default="operator", nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    auto_approve_policy: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    preconditions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    rollback_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class RecoveryExecution(Base, TimestampMixin):
    """Proposed, approved, running, completed, or rejected recovery execution."""

    __tablename__ = "recovery_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("remediation_actions.id", ondelete="RESTRICT"), nullable=False
    )
    action_key: Mapped[str] = mapped_column(String(80), nullable=False)
    target_service: Mapped[str] = mapped_column(String(80), nullable=False)
    proposed_by: Mapped[str] = mapped_column(String(80), default="remediation_planner", nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    expected_impact: Mapped[str] = mapped_column(Text, default="", nullable=False)
    risk_level: Mapped[str] = mapped_column(String(24), default="low", nullable=False)
    risk_tier: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    supporting_evidence: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    policy_decision: Mapped[str] = mapped_column(String(64), default="requires_human_approval", nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="pending_approval", nullable=False, index=True
    )  # pending_approval | approved | rejected | running | executed | failed | cancelled
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    precondition_result: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    execution_output: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprovalRecord(Base):
    __tablename__ = "approval_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    recovery_execution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("recovery_executions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    approver_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(24), nullable=False)  # approved | rejected
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class VerificationResult(Base):
    __tablename__ = "verification_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    recovery_execution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("recovery_executions.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(32), default="VERIFIED", nullable=False
    )  # NOT_STARTED | PENDING | VERIFYING | VERIFIED | FAILED | TIMED_OUT
    outcome: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # successful | partially_successful | failed | inconclusive
    health_check_passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    before_metrics: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    after_metrics: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    log_check_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    criteria_results: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    next_recommendation: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
