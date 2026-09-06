import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TestRecommendationsView } from './TestRecommendationsView';
import * as hooks from '../hooks/useQaOracle';

const PLAN = {
  test_plan: [
    { function_name: 'pay', file_path: 'm.py', test_type: 'direct', distance: 0, confidence: 0.9, change_kind: 'breaking', bug_count: 0, reason: 'changed', scenarios: ['Test pay directly'], estimated_effort_minutes: 120, priority: 'high' },
    { function_name: 'order', file_path: 'm.py', test_type: 'transitive', distance: 1, confidence: 0.6, change_kind: 'compatible', bug_count: 0, reason: 'callee', scenarios: ['Test order'], estimated_effort_minutes: 90, priority: 'medium' },
  ],
  markdown: '# QA Test Plan: feature\n',
  summary: {},
};

describe('TestRecommendationsView', () => {
  beforeEach(() => vi.restoreAllMocks());

  function mock() {
    vi.spyOn(hooks, 'useTestRecommendations').mockReturnValue({
      data: PLAN as never,
      loading: false,
      error: null,
      refetch: vi.fn(),
    });
  }

  it('renders the recommendation rows and summary', () => {
    mock();
    render(<TestRecommendationsView projectId="p" branch="feature" baseline="main" />);
    expect(screen.getByText('pay')).toBeInTheDocument();
    expect(screen.getByText('order')).toBeInTheDocument();
    expect(screen.getByText(/2 tests recommended/)).toBeInTheDocument();
  });

  it('expands a row to show scenarios', async () => {
    mock();
    render(<TestRecommendationsView projectId="p" branch="feature" baseline="main" />);
    await userEvent.click(screen.getByText('pay'));
    expect(screen.getByText('Test pay directly')).toBeInTheDocument();
  });

  it('copies markdown to the clipboard', async () => {
    mock();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<TestRecommendationsView projectId="p" branch="feature" baseline="main" />);
    await userEvent.click(screen.getByRole('button', { name: /Copy as Markdown/ }));
    expect(writeText).toHaveBeenCalledWith('# QA Test Plan: feature\n');
  });
});
