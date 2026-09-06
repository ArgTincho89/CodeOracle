import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LearningLoopUI } from './LearningLoopUI';
import * as api from '../api';

describe('LearningLoopUI', () => {
  beforeEach(() => vi.restoreAllMocks());

  it('submits the mark-bugfix request and shows the result', async () => {
    const spy = vi.spyOn(api, 'markBugfix').mockResolvedValue({
      id: '1',
      project_id: 'p',
      branch: 'feature',
      is_bug_fix: true,
      detected_by: 'manual',
      defect_history_updated: ['leaf', 'mid'],
    });

    render(<LearningLoopUI projectId="p" branch="feature" />);
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(spy).toHaveBeenCalledWith('p', 'feature', true, undefined);
    expect(await screen.findByRole('status')).toHaveTextContent('2 function(s) updated');
  });

  it('surfaces an error', async () => {
    vi.spyOn(api, 'markBugfix').mockRejectedValue(new Error('404: not found'));
    render(<LearningLoopUI projectId="p" branch="feature" />);
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('404: not found');
  });
});
