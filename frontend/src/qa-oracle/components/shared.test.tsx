import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RiskBadge, hours, pct } from './shared';

describe('shared helpers', () => {
  it('formats percentages and hours', () => {
    expect(pct(0.853)).toBe('85%');
    expect(hours(90)).toBe('1.5h');
  });

  it('renders a risk badge with the level label', () => {
    render(<RiskBadge level="RED" />);
    expect(screen.getByText(/RED — High risk/)).toBeInTheDocument();
  });
});
