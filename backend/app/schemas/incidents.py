"""Pydantic schemas for incidents, timelines, and structured multi-agent investigation outputs."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

INCIDENT_STATUSES = (
    "detected",
    "investigating",
    "root_cause_identified",
    "awaiting_approval",
    "recovery_running",
    "verifying",
    "resolved",
    "escalated",
    "failed_recovery",
    "reopened",
    "insufficient_evidence",
)


class IncidentCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str = ""
    severity: Literal["low", "medium", "high", "critical"] = "high"
    primary_service_slug: str | None = None
    affected_services: list[str] = Field(default_factory=list)
    provenance: Literal["real", "simulated"] = "real"


class IncidentUpdateRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    severity: Literal["low", "medium", "high", "critical"] | None = None
    status: str | None = None


class IncidentResponse(BaseModel):
    id: str
    incident_code: str
    workspace_id: str
    primary_service_id: str | None
    title: str
    description: str
    severity: str
    status: str
    affected_services: list[str]
    provenance: str
    experiment_id: str | None
    detection_source: str
    first_observed_at: datetime
    resolved_at: datetime | None
    root_cause_summary: str | None
    acknowledged: bool = False
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    verification_status: str = "NOT_STARTED"
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class IncidentEventResponse(BaseModel):
    id: str
    incident_id: str
    event_type: str
    actor: str
    summary: str
    details: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class EvidenceItemSchema(BaseModel):
    source: Literal["prometheus", "loki", "otel", "hindsight", "postgresql", "healthcheck", "anomaly_engine"]
    reference: str
    observation: str
    provenance: Literal["real", "simulated", "hypothesis"] = "real"


class SpecialistAgentOutput(BaseModel):
    """Structured output contract enforced on all specialist AI agents."""

    agent_name: str
    summary: str
    findings: list[EvidenceItemSchema] = Field(default_factory=list)
    possible_explanations: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)


class RootCauseProposalSchema(BaseModel):
    hypothesis: str
    suspected_service: str | None = None
    evidence: list[EvidenceItemSchema] = Field(default_factory=list)
    contradictory_evidence: list[str] = Field(default_factory=list)
    unverified_assumptions: list[str] = Field(default_factory=list)
    confidence_label: Literal["insufficient", "low", "moderate", "high"] = "low"
    calibration_status: Literal["uncalibrated"] = "uncalibrated"
    recommended_action: str | None = None


class CoordinatorOutputSchema(BaseModel):
    """Structured output contract for Root Cause Coordinator with mandatory abstention support."""

    status: Literal["investigation_complete", "insufficient_evidence"]
    abstention_message: str | None = None
    root_cause: RootCauseProposalSchema | None = None
    alternative_hypotheses: list[RootCauseProposalSchema] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    approval_required: bool = True
