"""Pydantic schemas for controlled recovery, verification, copilot, fault lab, and reports."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class RecoveryProposalRequest(BaseModel):
    incident_id: str
    action_key: str
    target_service: str
    rationale: str = ""
    expected_impact: str = ""


class ApprovalDecisionRequest(BaseModel):
    comment: str = ""


class ExecuteRecoveryRequest(BaseModel):
    developer_password: str | None = None
    developer_concern_acknowledged: bool = False


class RecoverIncidentRequest(BaseModel):
    developer_password: str | None = None
    developer_concern_acknowledged: bool = False


class AutoSolveToggleRequest(BaseModel):
    enabled: bool


class RemediationActionResponse(BaseModel):
    id: str
    action_key: str
    name: str
    description: str
    allowed_target: str
    risk_level: str
    risk_tier: int = 2
    required_role: str
    requires_approval: bool
    auto_approve_policy: bool = False
    timeout_seconds: int
    preconditions: list[str]
    rollback_notes: str
    is_enabled: bool

    model_config = {"from_attributes": True}


class RecoveryExecutionResponse(BaseModel):
    id: str
    workspace_id: str
    incident_id: str
    action_id: str
    action_key: str
    target_service: str
    proposed_by: str
    rationale: str
    expected_impact: str
    risk_level: str
    risk_tier: int = 2
    supporting_evidence: list[dict[str, Any]] = Field(default_factory=list)
    policy_decision: str = "requires_human_approval"
    status: str
    precondition_result: dict[str, Any]
    execution_output: dict[str, Any]
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class VerificationResultResponse(BaseModel):
    id: str
    incident_id: str
    recovery_execution_id: str | None
    status: str = "VERIFIED"
    outcome: str
    health_check_passed: bool
    before_metrics: dict[str, Any]
    after_metrics: dict[str, Any]
    log_check_summary: str
    criteria_results: list[dict[str, Any]]
    summary: str
    next_recommendation: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    verified_at: datetime

    model_config = {"from_attributes": True}


class CopilotChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    incident_id: str | None = None


class CopilotChatResponse(BaseModel):
    conversation_id: str
    reply: str
    provider_used: str | None
    model_used: str | None
    memory_status: str
    citations: list[dict[str, Any]] = Field(default_factory=list)


class FaultExperimentCreateRequest(BaseModel):
    scenario_key: Literal[
        "api_latency_spike",
        "http_5xx_spike",
        "database_unavailable",
        "network_degradation",
        "cpu_overload",
        "traffic_spike",
        "memory_pressure",
    ]
    duration_seconds: int = Field(default=60, ge=10, le=300)
    intensity: Literal["low", "medium", "high"] = "medium"


class ReportGenerateRequest(BaseModel):
    incident_id: str
    report_format: Literal["markdown", "pdf", "json"] = "markdown"
