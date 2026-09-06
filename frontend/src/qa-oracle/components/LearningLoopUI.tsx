import { useState } from 'react';
import { markBugfix, type MarkBugfixResult } from '../api';

export type LearningLoopUIProps = {
  projectId: string;
  branch: string;
};

export function LearningLoopUI({ projectId, branch }: LearningLoopUIProps) {
  const [isBugFix, setIsBugFix] = useState(true);
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<MarkBugfixResult | null>(null);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    markBugfix(projectId, branch, isBugFix, reason || undefined)
      .then((res) => setResult(res))
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : String(err)),
      )
      .finally(() => setSubmitting(false));
  };

  return (
    <section className="qa-view" aria-labelledby="qa-learn-heading">
      <h2 id="qa-learn-heading">Learning Loop — mark "{branch}"</h2>
      <form onSubmit={submit} className="qa-form">
        <label>
          <input
            type="checkbox"
            checked={isBugFix}
            onChange={(e) => setIsBugFix(e.target.checked)}
          />
          This branch is a bug fix
        </label>
        <label>
          Reason (optional)
          <input
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={500}
          />
        </label>
        <button type="submit" disabled={submitting}>
          {submitting ? 'Saving…' : 'Save'}
        </button>
      </form>

      {error && (
        <p className="qa-status qa-status--error" role="alert">
          {error}
        </p>
      )}
      {result && (
        <p className="qa-status" role="status">
          Saved. is_bug_fix = {String(result.is_bug_fix)};{' '}
          {result.defect_history_updated.length} function(s) updated in defect
          history{result.defect_history_updated.length
            ? `: ${result.defect_history_updated.join(', ')}`
            : ''}
          .
        </p>
      )}
    </section>
  );
}

export default LearningLoopUI;
