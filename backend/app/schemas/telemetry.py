"""Pydantic schemas for services, telemetry, alerts, and anomaly detection."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ServiceResponse(BaseModel):
    id: str
    workspace_id: str
    slug: str
    name: str
    service_type: str
    environment: str
    owner: str
    health_endpoint: str | None
    status: str
    last_checked_at: datetime | None
    version: str
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    model_config = {"from_attributes": True}


class DependencyEdgeResponse(BaseModel):
    id: str
    source_service_id: str
    target_service_id: str
    source_slug: str
    target_slug: str
    dependency_type: str
    criticality: str


class TelemetrySourceResponse(BaseModel):
    id: str
    name: str
    source_type: str
    endpoint_url: str
    status: str
    is_enabled: bool
    last_checked_at: datetime | None
    last_error: str | None

    model_config = {"from_attributes": True}


class AnomalyAlertSchema(BaseModel):
    metric_name: str
    observed_value: float
    baseline_value: float | None = None
    threshold_value: float
    time_window: str = "5m"
    severity: Literal["low", "medium", "high", "critical"]
    detection_method: str
    source: str
    provenance: Literal["real", "simulated"] = "real"
    message: str
    detected_at: datetime
