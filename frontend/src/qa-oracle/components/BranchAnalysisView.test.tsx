import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { BranchAnalysisView } from './BranchAnalysisView';
import * as hooks from '../hooks/useQaOracle';

const DATA = {
  id: '1',
  status: 'completed',
  analysis: {
    impacted_nodes: [
      { source_symbol: 'caller_one', target_symbol: 'affected_one', distance: 1, confidence: 0.85, call_frequency: 3 },
      { source_symbol: 'caller_two', target_symbol: 'affected_two', distance: 2, confidence: 0.72, call_frequency: null },
    ],
    statistics: {},
    cached: false,
  },
  changed_symbols: [{ name: 'root', change_type: 'breaking', file_path: 'm.py', old_signature: null, new_signature: null }],
  contract_analysis: [],
  deprecation_info: [],
  external_api_calls: [],
  pagination: null,
  polling_url: null,
};

function mockData() {
  vi.spyOn(hooks, 'useImpactAnalysis').mockReturnValue({
    data: DATA as never,
    loading: false,
    error: null,
    refetch: vi.fn(),
  });
}

describe('BranchAnalysisView', () => {
  beforeEach(() => vi.restoreAllMocks());

  it('renders the impacted-function rows', () => {
    mockData();
    render(<BranchAnalysisView projectId="p" branch="feature" baseline="main" />);
    const table = screen.getByRole('table');
    expect(within(table).getByText('affected_one')).toBeInTheDocument();
    expect(within(table).getByText('affected_two')).toBeInTheDocument();
    expect(
      screen.getByRole('heading', { name: /Branch: feature vs\. main/ }),
    ).toBeInTheDocument();
  });

  it('shows an error message when the API fails', () => {
    vi.spyOn(hooks, 'useImpactAnalysis').mockReturnValue({
      data: null,
      loading: false,
      error: '500: boom',
      refetch: vi.fn(),
    });
    render(<BranchAnalysisView projectId="p" branch="feature" baseline="main" />);
    expect(screen.getByRole('alert')).toHaveTextContent('500: boom');
  });

  it('updates the details panel when a row is clicked', async () => {
    mockData();
    render(<BranchAnalysisView projectId="p" branch="feature" baseline="main" />);
    const dataRows = screen.getAllByRole('row').slice(1); // drop the header row
    await userEvent.click(dataRows[0]);
    const details = screen.getByLabelText('Details');
    expect(details).toHaveTextContent('affected_one');
    expect(details).toHaveTextContent('85%');
  });

  it('filters rows by minimum distance', async () => {
    mockData();
    render(<BranchAnalysisView projectId="p" branch="feature" baseline="main" />);
    expect(screen.getAllByRole('row')).toHaveLength(3); // header + 2
    await userEvent.click(screen.getByRole('button', { name: 'Reset filters' }));
    expect(screen.getByText(/2 shown/)).toBeInTheDocument();
  });
});
