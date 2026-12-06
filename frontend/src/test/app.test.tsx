import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { AuthProvider } from '../contexts/AuthContext';
import { CopilotPage } from '../pages/CopilotPage';
import { FaultLabPage } from '../pages/FaultLabPage';
import { IncidentsPage } from '../pages/IncidentsPage';
import { LoginPage } from '../pages/LoginPage';
import { MonitoringPage } from '../pages/MonitoringPage';
import { RecoveryPage } from '../pages/RecoveryPage';

describe('Project Sentinel Frontend Components & Pages', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it('renders StatusBadge and EmptyState accurately', () => {
    render(
      <div>
        <StatusBadge label="simulated" />
        <EmptyState title="No telemetry" description="Waiting for Prometheus" />
      </div>
    );
    expect(screen.getByText('simulated')).toBeInTheDocument();
    expect(screen.getByText('No telemetry')).toBeInTheDocument();
  });

  it('renders LoginPage with sign-in form and mode toggle', () => {
    render(
      <AuthProvider>
        <LoginPage />
      </AuthProvider>
    );
    expect(screen.getByText('Project Sentinel')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Sign In/i })).toBeInTheDocument();
  });

  it('loads and renders FaultLabPage scenarios from backend API', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url.includes('/api/fault-lab/scenarios')) {
          return Promise.resolve({
            ok: true,
            json: () =>
              Promise.resolve([
                {
                  scenario_key: 'api_latency_spike',
                  name: 'API Latency Spike',
                  target_service: 'demo-api',
                  description: 'Injects latency',
                  tool: 'demo_api_fault_hook',
                  default_duration_seconds: 60,
                },
              ]),
          });
        }
        return Promise.resolve({ ok: true, json: () => Promise.resolve([]) });
      })
    );

    render(
      <MemoryRouter>
        <FaultLabPage />
      </MemoryRouter>
    );
    await waitFor(() => {
      expect(screen.getByText('API Latency Spike')).toBeInTheDocument();
    });
    expect(screen.getByText('simulated')).toBeInTheDocument();
  });

  it('loads RecoveryPage action catalog and approval controls', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url.includes('/api/recovery/actions')) {
          return Promise.resolve({
            ok: true,
            json: () =>
              Promise.resolve([
                {
                  id: 'act-1',
                  action_key: 'restore_demo_config',
                  name: 'Restore Known-Good Demo Configuration',
                  description: 'Reset demo config',
                  allowed_target: 'demo-api',
                  risk_level: 'low',
                  required_role: 'operator',
                  requires_approval: true,
                  timeout_seconds: 25,
                  preconditions: [],
                  rollback_notes: '',
                  is_enabled: true,
                },
              ]),
          });
        }
        if (url.includes('/api/recovery/executions')) {
          return Promise.resolve({
            ok: true,
            json: () =>
              Promise.resolve([
                {
                  id: 'exec-1',
                  incident_id: 'inc-1',
                  action_key: 'restore_demo_config',
                  target_service: 'demo-api',
                  proposed_by: 'remediation_planner',
                  rationale: 'Reset fault config',
                  expected_impact: 'Restores latency',
                  risk_level: 'low',
                  status: 'pending_approval',
                  execution_output: {},
                  error_message: null,
                  started_at: null,
                  completed_at: null,
                  created_at: new Date().toISOString(),
                },
              ]),
          });
        }
        return Promise.resolve({ ok: true, json: () => Promise.resolve([]) });
      })
    );

    render(
      <MemoryRouter>
        <RecoveryPage />
      </MemoryRouter>
    );
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Approve/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Reject/i })).toBeInTheDocument();
    });
  });

  it('supports Copilot conversation delete with confirmation dialog', async () => {
    let deleted = false;
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string, init?: RequestInit) => {
        if (url.includes('/api/copilot/conversations/') && init?.method === 'DELETE') {
          deleted = true;
          return Promise.resolve({ ok: true, json: () => Promise.resolve({ deleted: true }) });
        }
        if (url.includes('/api/copilot/conversations')) {
          return Promise.resolve({
            ok: true,
            json: () => Promise.resolve(deleted ? [] : [{ id: 'c1', title: 'Incident Chat 1' }]),
          });
        }
        if (url.includes('/api/memory/status')) {
          return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: 'success' }) });
        }
        return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
      })
    );

    render(
      <MemoryRouter>
        <CopilotPage />
      </MemoryRouter>
    );
    await waitFor(() => {
      expect(screen.getByText('Incident Chat 1')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByLabelText('Delete Incident Chat 1'));
    expect(screen.getByText('Delete Conversation?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Confirm Delete/i }));
    await waitFor(() => {
      expect(screen.getByText('No conversations yet')).toBeInTheDocument();
    });
  });

  it('renders MonitoringPage unavailable state without fabricated metrics', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          json: () =>
            Promise.resolve({
              last_updated: new Date().toISOString(),
              telemetry_sources: [
                { id: '1', name: 'Prometheus', source_type: 'prometheus', endpoint_url: 'http://prometheus:9090', status: 'unavailable', last_error: 'timeout' },
              ],
              services: [{ id: 's1', slug: 'demo-api', name: 'Demo API', status: 'down', last_checked_at: null }],
              live_metrics: { available: false, source: 'prometheus', provenance: 'real', error: 'Prometheus unreachable', metrics: {} },
              firing_alerts: [],
              logs: { available: false, error: 'Loki down', logs: [] },
              traces: { available: false, source: 'otel', traces: [] },
            }),
        })
      )
    );

    render(
      <MemoryRouter>
        <MonitoringPage />
      </MemoryRouter>
    );
    await waitFor(() => {
      expect(screen.getByText('Monitoring Unavailable')).toBeInTheDocument();
    });
  });

  it('renders IncidentsPage Auto-Solve toggle and DB developer password modal', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url.includes('/api/incidents/auto-solve')) {
          return Promise.resolve({ ok: true, json: () => Promise.resolve({ enabled: true }) });
        }
        if (url.includes('/api/incidents')) {
          return Promise.resolve({
            ok: true,
            json: () =>
              Promise.resolve([
                {
                  id: 'inc-db-1',
                  incident_code: 'INC-099',
                  title: 'Demo PostgreSQL Database down',
                  description: 'TCP 5432 failed',
                  severity: 'critical',
                  status: 'detected',
                  affected_services: ['demo-postgres'],
                  provenance: 'real',
                  first_observed_at: new Date().toISOString(),
                },
              ]),
          });
        }
        return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
      })
    );

    render(
      <MemoryRouter>
        <IncidentsPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText(/Auto-Solve with AI: ON/i)).toBeInTheDocument();
      expect(screen.getByText('INC-099')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Recover/i }));
    expect(screen.getByText(/Developer Consent Required/i)).toBeInTheDocument();
  });
});
