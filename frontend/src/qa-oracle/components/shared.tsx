import type { ReactNode } from 'react';

export const pct = (value: number): string => `${Math.round(value * 100)}%`;
export const hours = (minutes: number): string => `${Math.round((minutes / 60) * 10) / 10}h`;

export function StatusLine({
  loading,
  error,
}: {
  loading: boolean;
  error: string | null;
}): ReactNode {
  if (loading) {
    return (
      <p className="qa-status" role="status" aria-live="polite">
        Loading…
      </p>
    );
  }
  if (error) {
    return (
      <p className="qa-status qa-status--error" role="alert">
        {error}
      </p>
    );
  }
  return null;
}

export function RiskBadge({
  level,
  onClick,
}: {
  level: 'GREEN' | 'YELLOW' | 'RED';
  onClick?: () => void;
}): ReactNode {
  const labels: Record<typeof level, string> = {
    GREEN: 'Low risk',
    YELLOW: 'Medium risk',
    RED: 'High risk',
  };
  const Tag = onClick ? 'button' : 'span';
  return (
    <Tag
      className={`qa-risk qa-risk--${level.toLowerCase()}`}
      onClick={onClick}
      aria-label={`Risk level: ${labels[level]}`}
      type={onClick ? 'button' : undefined}
    >
      {level} — {labels[level]}
    </Tag>
  );
}

export function copyToClipboard(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  return Promise.reject(new Error('clipboard unavailable'));
}
