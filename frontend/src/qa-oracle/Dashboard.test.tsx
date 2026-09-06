import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { QaOracleDashboard } from './Dashboard';

describe('QaOracleDashboard', () => {
  it('renders the tab list and prompts for a project', () => {
    render(<QaOracleDashboard />);
    expect(screen.getByRole('heading', { name: 'QA Oracle' })).toBeInTheDocument();
    expect(screen.getAllByRole('tab')).toHaveLength(4);
    expect(screen.getByText(/Enter a project ID and branch/)).toBeInTheDocument();
  });

  it('switches tabs', async () => {
    render(<QaOracleDashboard />);
    await userEvent.click(screen.getByRole('tab', { name: 'Environment Comparison' }));
    expect(
      screen.getByRole('tab', { name: 'Environment Comparison' }),
    ).toHaveAttribute('aria-selected', 'true');
  });
});
