import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EnvironmentComparisonView } from './EnvironmentComparisonView';
import * as hooks from '../hooks/useQaOracle';

const RESULT = {
  from_env_summary: { env: 'INT', num_changed: 2, num_impacted: 3, num_recommendations: 4 },
  to_env_summary: { env: 'PRE', num_changed: 3, num_impacted: 5, num_recommendations: 6 },
  merged_test_plan: [
    { function_name: 'a', file_path: null, test_type: 'direct', distance: 0, confidence: 0.9, change_kind: 'breaking', bug_count: 0, reason: '', scenarios: [], estimated_effort_minutes: 120, priority: 'high' },
    { function_name: 'c', file_path: null, test_type: 'direct', distance: 0, confidence: 0.8, change_kind: 'breaking', bug_count: 0, reason: '', scenarios: [], estimated_effort_minutes: 120, priority: 'high' },
  ],
  delta: {
    added: [{ function_name: 'c' }],
    removed: [],
    changed: [{ function_name: 'a', from_confidence: 0.5, to_confidence: 0.9 }],
  },
  risk_level: 'RED',
  risk: { risk_level: 'RED', avg_confidence: 0.85, breaking_count: 2, deprecation_count: 0, external_api_count: 1, summary: 'High risk' },
};

describe('EnvironmentComparisonView', () => {
  beforeEach(() => vi.restoreAllMocks());

  function mock() {
    vi.spyOn(hooks, 'useEnvironmentComparison').mockReturnValue({
      data: RESULT as never,
      loading: false,
      error: null,
      refetch: vi.fn(),
    });
  }

  it('renders both env cards and the merged plan', () => {
    mock();
    render(<EnvironmentComparisonView projectId="p" fromEnv="INT" toEnv="PRE" baseline="main" />);
    expect(screen.getByRole('heading', { name: /INT → PRE/ })).toBeInTheDocument();
    expect(screen.getByText(/Merged test plan \(2\)/)).toBeInTheDocument();
    expect(screen.getByText('new')).toBeInTheDocument(); // delta for "c"
  });

  it('shows a RED risk badge that expands on click', async () => {
    mock();
    render(<EnvironmentComparisonView projectId="p" fromEnv="INT" toEnv="PRE" baseline="main" />);
    const badge = screen.getByRole('button', { name: /Risk level: High risk/ });
    expect(badge).toHaveClass('qa-risk--red');
    await userEvent.click(badge);
    expect(screen.getByText('High risk')).toBeInTheDocument();
  });

  it('prompts for envs when they are missing', () => {
    render(<EnvironmentComparisonView projectId="p" fromEnv="" toEnv="" baseline="main" />);
    expect(screen.getByText(/Enter a "from" and "to" environment/)).toBeInTheDocument();
  });
});
