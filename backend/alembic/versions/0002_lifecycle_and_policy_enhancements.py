"""Add incident acknowledgement, investigation states, 3-level risk tiers, verification states, and live report versioning.

Revision ID: 0002_lifecycle_and_policy_enhancements
Revises: 0001_initial_schema
Create Date: 2026-12-05
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_lifecycle_policy"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector: sa.Inspector, table: str, column: str) -> bool:
    return any(col["name"] == column for col in inspector.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # alerts
    if not _has_column(inspector, "alerts", "fingerprint"):
        op.add_column("alerts", sa.Column("fingerprint", sa.String(128), nullable=True))
        op.create_index("ix_alerts_fingerprint", "alerts", ["fingerprint"])
    if not _has_column(inspector, "alerts", "acknowledged"):
        op.add_column("alerts", sa.Column("acknowledged", sa.Boolean(), nullable=False, server_default=sa.false()))
    if not _has_column(inspector, "alerts", "acknowledged_by"):
        op.add_column("alerts", sa.Column("acknowledged_by", sa.String(120), nullable=True))
    if not _has_column(inspector, "alerts", "acknowledged_at"):
        op.add_column("alerts", sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True))

    # incidents
    if not _has_column(inspector, "incidents", "acknowledged"):
        op.add_column("incidents", sa.Column("acknowledged", sa.Boolean(), nullable=False, server_default=sa.false()))
    if not _has_column(inspector, "incidents", "acknowledged_by"):
        op.add_column("incidents", sa.Column("acknowledged_by", sa.String(120), nullable=True))
    if not _has_column(inspector, "incidents", "acknowledged_at"):
        op.add_column("incidents", sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True))
    if not _has_column(inspector, "incidents", "verification_status"):
        op.add_column("incidents", sa.Column("verification_status", sa.String(32), nullable=False, server_default="NOT_STARTED"))

    # investigation_sessions
    if not _has_column(inspector, "investigation_sessions", "error_message"):
        op.add_column("investigation_sessions", sa.Column("error_message", sa.Text(), nullable=True))
    if not _has_column(inspector, "investigation_sessions", "started_at"):
        op.add_column("investigation_sessions", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    if not _has_column(inspector, "investigation_sessions", "completed_at"):
        op.add_column("investigation_sessions", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))

    # remediation_actions
    if not _has_column(inspector, "remediation_actions", "risk_tier"):
        op.add_column("remediation_actions", sa.Column("risk_tier", sa.Integer(), nullable=False, server_default="2"))
    if not _has_column(inspector, "remediation_actions", "auto_approve_policy"):
        op.add_column("remediation_actions", sa.Column("auto_approve_policy", sa.Boolean(), nullable=False, server_default=sa.false()))

    # recovery_executions
    if not _has_column(inspector, "recovery_executions", "risk_tier"):
        op.add_column("recovery_executions", sa.Column("risk_tier", sa.Integer(), nullable=False, server_default="2"))
    if not _has_column(inspector, "recovery_executions", "supporting_evidence"):
        op.add_column("recovery_executions", sa.Column("supporting_evidence", sa.JSON(), nullable=False, server_default="[]"))
    if not _has_column(inspector, "recovery_executions", "policy_decision"):
        op.add_column("recovery_executions", sa.Column("policy_decision", sa.String(64), nullable=False, server_default="requires_human_approval"))

    # verification_results
    if not _has_column(inspector, "verification_results", "status"):
        op.add_column("verification_results", sa.Column("status", sa.String(32), nullable=False, server_default="VERIFIED"))
    if not _has_column(inspector, "verification_results", "next_recommendation"):
        op.add_column("verification_results", sa.Column("next_recommendation", sa.Text(), nullable=True))
    if not _has_column(inspector, "verification_results", "started_at"):
        op.add_column("verification_results", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    if not _has_column(inspector, "verification_results", "completed_at"):
        op.add_column("verification_results", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))

    # generated_reports
    if not _has_column(inspector, "generated_reports", "json_content"):
        op.add_column("generated_reports", sa.Column("json_content", sa.JSON(), nullable=False, server_default="{}"))
    if not _has_column(inspector, "generated_reports", "version"):
        op.add_column("generated_reports", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    if not _has_column(inspector, "generated_reports", "last_trigger_event"):
        op.add_column("generated_reports", sa.Column("last_trigger_event", sa.String(64), nullable=False, server_default="manual"))
    if not _has_column(inspector, "generated_reports", "updated_at"):
        op.add_column("generated_reports", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade() -> None:
    op.drop_column("generated_reports", "updated_at")
    op.drop_column("generated_reports", "last_trigger_event")
    op.drop_column("generated_reports", "version")
    op.drop_column("generated_reports", "json_content")

    op.drop_column("verification_results", "completed_at")
    op.drop_column("verification_results", "started_at")
    op.drop_column("verification_results", "next_recommendation")
    op.drop_column("verification_results", "status")

    op.drop_column("recovery_executions", "policy_decision")
    op.drop_column("recovery_executions", "supporting_evidence")
    op.drop_column("recovery_executions", "risk_tier")

    op.drop_column("remediation_actions", "auto_approve_policy")
    op.drop_column("remediation_actions", "risk_tier")

    op.drop_column("investigation_sessions", "completed_at")
    op.drop_column("investigation_sessions", "started_at")
    op.drop_column("investigation_sessions", "error_message")

    op.drop_column("incidents", "verification_status")
    op.drop_column("incidents", "acknowledged_at")
    op.drop_column("incidents", "acknowledged_by")
    op.drop_column("incidents", "acknowledged")

    op.drop_column("alerts", "acknowledged_at")
    op.drop_column("alerts", "acknowledged_by")
    op.drop_column("alerts", "acknowledged")
    op.drop_index("ix_alerts_fingerprint", table_name="alerts")
    op.drop_column("alerts", "fingerprint")
