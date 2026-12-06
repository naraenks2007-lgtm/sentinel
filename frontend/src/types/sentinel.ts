export interface User {
  id: string;
  email: string;
  full_name: string;
  role: 'viewer' | 'operator' | 'admin';
  is_active: boolean;
  default_workspace_id: string | null;
}

export interface ServiceItem {
  id: string;
  workspace_id: string;
  slug: string;
  name: string;
  service_type: string;
  environment: string;
  owner: string;
  health_endpoint: string | null;
  status: string;
  last_checked_at: string | null;
  version: string;
  metadata_json: Record<string, unknown>;
}

export interface IncidentItem {
  id: string;
  incident_code: string;
  title: string;
  description: string;
  severity: 'low' | 'medium' | 'high' | 'critical';
  status: string;
  affected_services: string[];
  provenance: 'real' | 'simulated';
  detection_source: string;
  acknowledged?: boolean;
  acknowledged_by?: string | null;
  verification_status?: string;
  first_observed_at: string;
  resolved_at: string | null;
  root_cause_summary: string | null;
  created_at: string;
  updated_at: string;
}

export interface DashboardSummary {
  workspace: { id: string; slug: string; name: string };
  overall_health: string;
  monitored_services: number;
  healthy_services: number;
  service_availability_pct: number | null;
  active_incidents: number;
  resolved_incidents: number;
  firing_alerts: number;
  critical_alerts: number;
  telemetry: {
    available: boolean;
    source: string;
    provenance: string;
    error?: string;
    metrics: {
      request_rate_rps: number | null;
      error_rate_pct: number | null;
      avg_latency_ms: number | null;
      p95_latency_ms: number | null;
      p99_latency_ms: number | null;
      cpu_utilization_pct: number | null;
      memory_utilization_pct: number | null;
    };
  };
  ai_investigation_status: string;
  recovery_status: string;
  memory_status: string;
  llm_provider_status: {
    primary_provider: string;
    groq: { configured: boolean; model: string };
    openrouter: { configured: boolean; model: string };
    hindsight: { configured: boolean; bank_id: string };
    ollama_enabled: boolean;
  };
}

export interface DependencyGraph {
  nodes: Array<{
    id: string;
    slug: string;
    name: string;
    service_type: string;
    status: string;
    owner: string;
    version: string;
    last_checked_at: string | null;
  }>;
  edges: Array<{
    id: string;
    source_service_id: string;
    target_service_id: string;
    source_slug: string;
    target_slug: string;
    dependency_type: string;
    criticality: string;
  }>;
}

export interface RemediationAction {
  id: string;
  action_key: string;
  name: string;
  description: string;
  allowed_target: string;
  risk_level: string;
  risk_tier?: number;
  required_role: string;
  requires_approval: boolean;
  auto_approve_policy?: boolean;
  timeout_seconds: number;
  preconditions: string[];
  rollback_notes: string;
  is_enabled: boolean;
}

export interface RecoveryExecution {
  id: string;
  incident_id: string;
  action_key: string;
  target_service: string;
  proposed_by: string;
  rationale: string;
  expected_impact: string;
  risk_level: string;
  risk_tier?: number;
  policy_decision?: string;
  status: string;
  execution_output: Record<string, unknown>;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface FaultScenario {
  scenario_key: string;
  name: string;
  target_service: string;
  description: string;
  tool: string;
  default_duration_seconds: number;
}

export interface FaultExperiment {
  id: string;
  scenario_key: string;
  target_service: string;
  status: string;
  duration_seconds: number;
  is_simulated: boolean;
  incident_id: string | null;
  started_at: string;
  ended_at: string | null;
}
