import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { EmptyState } from '../components/EmptyState';
import { StatusBadge } from '../components/StatusBadge';
import { AuthProvider } from '../contexts/AuthContext';
import { FaultLabPage } from '../pages/FaultLabPage';
import { LoginPage } from '../pages/LoginPage';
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
});
